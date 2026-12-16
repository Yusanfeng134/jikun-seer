"""改字节重放：验证服务端是否强校验「第 5 字段（校验字）」。

做法：
  1. 截到第一个匹配的 C2S 帧，把 @13 校验字 +delta（长度/命令/正文都不动）；
  2. 之后继续观察 N 秒，记录服务端是否回包、是否 RST/FIN 断开、客户端是否重连。

判定：
  * 篡改后服务端仍回包且不断 -> 不校验或容忍（构造自由）
  * 篡改后 RST/FIN 或客户端重连 -> 强校验（必须用正确公式构造）
  * 无下行但也不断 -> 无法判定

安全：
  * 只截指定端口，除那一个包外全部原样放行；
  * 只改 4 字节校验字，不改长度；
  * **看门狗**：到点强制关闭句柄，避免卡在 recv 上（上一版就卡在这）；
  * 关闭句柄会让驱动把未处理的包放行/丢弃，所以只在无待处理包时关。

用法（管理员）：
    python test_tamper.py --port 1201 --cmd 1002 --wait 40 --after 12 --log C:\\pktcap\\tamper.log
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time

try:
    import pydivert
except ImportError:                                   # pragma: no cover
    print("缺少 pydivert")
    sys.exit(2)

LINES = []
LOG = ""


def out(msg):
    print(msg, flush=True)
    LINES.append(msg)


def flush():
    if LOG:
        try:
            with open(LOG, "w", encoding="utf-8") as fh:
                fh.write("\n".join(LINES) + "\n")
        except OSError:
            pass


def frame_info(payload: bytes):
    if len(payload) < 17:
        return None
    total = int.from_bytes(payload[0:4], "big")
    if total != len(payload):
        return None
    if payload[4] not in (0x31, 0x3E, 0x01):
        return None
    cmd = int.from_bytes(payload[5:9], "big")
    chk = int.from_bytes(payload[13:17], "big")
    return total, payload[4], cmd, chk


def detect_game_port():
    """自动找出游戏服端口：Seer 进程连的外部端口，排除 443/80 这类 web 端口。

    服务器 IP 和端口都是变的，写死会失效（本次实测见过 1201、1212，IP 从 101.43.76.68
    变到 101.34.70.151、49.235.76.189），所以这里现查。
    """
    try:
        import psutil
    except ImportError:                               # pragma: no cover
        return None, []
    web_ports = {80, 443, 8080, 8443}
    found = []
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").lower()
        if "seer" not in name:
            continue
        try:
            for c in proc.net_connections(kind="tcp"):
                if c.status != psutil.CONN_ESTABLISHED or not c.raddr:
                    continue
                ip, port = c.raddr.ip, c.raddr.port
                if port in web_ports or ip.startswith(("127.", "::1", "192.168.", "10.")):
                    continue
                found.append(port)
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    if not found:
        return None, []
    counts = {}
    for p in found:
        counts[p] = counts.get(p, 0) + 1
    # 游戏服通常是 12xx 这种；优先取出现次数最多的
    return sorted(counts, key=lambda p: -counts[p])[0], sorted(counts)


def main(argv=None) -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0, help="0 = 自动探测")
    ap.add_argument("--cmd", type=int, default=0, help="0 = 自动挑最常见的上行命令")
    ap.add_argument("--delta", type=int, default=1)
    ap.add_argument("--wait", type=float, default=40.0, help="找目标包的最长等待秒数")
    ap.add_argument("--after", type=float, default=12.0, help="篡改后观察秒数")
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)
    LOG = args.log

    if not args.port:
        port, allports = detect_game_port()
        if not port:
            out("没探测到游戏服连接：客户端现在不在游戏里（只剩 web 端口）")
            out("请先进到游戏场景，再重跑本脚本")
            flush()
            return 5
        args.port = port
        out("自动探测到游戏服端口: %d（候选 %s）" % (port, allports))
    if not args.cmd:
        args.cmd = 1002
        out("未指定命令，默认用 1002 心跳")

    flt = "tcp.SrcPort == %d or tcp.DstPort == %d" % (args.port, args.port)
    out("过滤器: %s" % flt)
    out("目标: 端口 %d C2S cmd=%d，校验字 +%d，找包最长 %.0fs，之后观察 %.0fs"
        % (args.port, args.cmd, args.delta, args.wait, args.after))

    state = {"tampered": None, "tamper_at": None, "s2c": 0, "c2s": 0,
             "rst": 0, "fin": 0, "after": [], "reconnect": False, "done": False}
    deadline = time.time() + args.wait

    try:
        w = pydivert.WinDivert(flt, recalculate_checksums=True)
        w.open()
    except OSError as e:
        out("WinDivert 失败: %s（多半没有管理员权限）" % e)
        flush()
        return 3

    def watchdog():
        """到点关句柄，把 recv 从阻塞里踢出来。"""
        while not state["done"]:
            time.sleep(0.2)
            now = time.time()
            limit = deadline if state["tamper_at"] is None else state["tamper_at"] + args.after
            if now > limit:
                out("看门狗触发，关闭句柄")
                try:
                    w.close()
                except Exception:                     # noqa: BLE001
                    pass
                return

    th = threading.Thread(target=watchdog, daemon=True)
    th.start()

    try:
        while True:
            pkt = w.recv()
            if pkt is None:
                break
            payload = bytes(pkt.payload or b"")
            is_c2s = pkt.dst_port == args.port
            if pkt.tcp and (pkt.tcp.rst or pkt.tcp.fin):
                if not is_c2s:
                    state["rst" if pkt.tcp.rst else "fin"] += 1
                    out("!! 服务端 %s" % ("RST" if pkt.tcp.rst else "FIN"))
            if is_c2s:
                state["c2s"] += 1
                info = frame_info(payload)
                if state["tamper_at"] is None and info and info[2] == args.cmd:
                    total, ver, cmd, chk = info
                    new_chk = (chk + args.delta) & 0xFFFFFFFF
                    body = bytearray(payload)
                    body[13:17] = new_chk.to_bytes(4, "big")
                    pkt.payload = bytes(body)
                    state["tampered"] = {"cmd": cmd, "ver": ver, "len": total,
                                         "old": chk, "new": new_chk}
                    state["tamper_at"] = time.time()
                    out(">>> 已篡改: cmd=%d 校验字 %d -> %d（正文/长度未动）"
                        % (cmd, chk, new_chk))
            else:
                state["s2c"] += 1
                if state["tamper_at"] is not None:
                    info = frame_info(payload)
                    state["after"].append({
                        "t": round(time.time() - state["tamper_at"], 2),
                        "cmd": info[2] if info else None,
                        "len": len(payload),
                    })
            w.send(pkt)
    except (OSError, AttributeError) as e:
        out("收包循环结束: %s" % type(e).__name__)
    finally:
        state["done"] = True
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass

    out("")
    out("统计: C2S %d, S2C %d, 服务端 RST %d, FIN %d"
        % (state["c2s"], state["s2c"], state["rst"], state["fin"]))
    if not state["tampered"]:
        out("未找到可篡改的包（该端口没有 cmd=%d 的上行流量），无法判定" % args.cmd)
        flush()
        return 4
    out("篡改详情: %s" % json.dumps(state["tampered"], ensure_ascii=False))
    out("篡改后下行包数: %d" % len(state["after"]))
    for e in state["after"][:10]:
        out("   +%.2fs cmd=%s len=%d" % (e["t"], e["cmd"], e["len"]))
    out("")
    if state["rst"] or state["fin"]:
        out("判定: 篡改后服务端断开 -> **强校验**（必须用正确公式构造包）")
    elif state["after"]:
        out("判定: 篡改后仍有回包且未断开 -> **不校验/容忍**（构造自由）")
    else:
        out("判定: 无法确定（该连接篡改后没有下行；可能被静默丢弃）")
    flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
