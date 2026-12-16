"""校验字接管层：自己维护 C2S 的滚动校验字链。

为什么需要它：改字节实验证明**服务端强校验**校验字（差 1 就 0.01 秒 FIN）。
而校验字是滚动链——客户端内存里维护自己的状态，一旦我们改了中间一包，
它后面每包都会对不上。所以要做任何协议层的"改写/插入"，必须**接管整条链**：
由我们读出每包、按公式重算 @13、再放行。客户端自己那份状态就无关紧要了。

两种模式：

  --mode validate（默认，零风险）
      只重算并与客户端原值比对，**一个字节都不改**。
      统计"逐包一致率"。如果长期 100%，说明模型完整，才有资格接管。

  --mode takeover
      用我们算出的值替换 @13。若某包算不出来/对不上，**回退放原包**，
      宁可不改也不掉线。

规则（全部来自静态分析 + 三批实抓验证）：
  公式  : state = state - state/3 + 113 + bodyLen%17 + cmdID%23 + xor(body) + 7
          （C# 整除向零截断；xor(body) 为本包正文所有字节异或）
  不推进: cmdID <= 1000 的包不参与，不推进状态
  重置  : 收到 cmdID ∈ {1001, 41463, 42387} 的**响应**时，state = 响应的 @13

用法（管理员，需在游戏内）：
    python relay_checksum.py --mode validate --seconds 120 --log C:\\pktcap\\relay.log
    python relay_checksum.py --mode takeover --seconds 120 --log C:\\pktcap\\relay.log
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
    pydivert = None        # 惰性可选：仅接管/校验进程需要，客户端不需要

RESET_CMDS = {1001, 41463, 42387}
VALID_VERSIONS = (0x31, 0x3E, 0x01)

LINES = []
LOG = ""


def out(msg):
    print(msg, flush=True)
    LINES.append(msg)


def flush_log():
    if LOG:
        try:
            with open(LOG, "w", encoding="utf-8") as fh:
                fh.write("\n".join(LINES) + "\n")
        except OSError:
            pass


# ---------------------------------------------------------------- 公式
def next_checksum(state: int, cmd: int, body: bytes) -> int:
    """客户端 SocketEncryptImpl 的递推公式（C# 整除向零截断）。"""
    def idiv(a, b):
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b >= 0) else -q

    x = 0
    for b in body:
        x ^= b
    r = state - idiv(state, 3) + 113 + (len(body) % 17) + (cmd % 23) + x + 7
    return r & 0xFFFFFFFF


def split_frames(payload: bytes):
    """切出完整帧；返回 (frames, 未消费尾部)。frames 元素为 (offset, total, ver, cmd, chk)。"""
    frames = []
    i = 0
    n = len(payload)
    while i + 17 <= n:
        total = int.from_bytes(payload[i:i + 4], "big")
        if total < 17 or total > 4 * 1024 * 1024 or total > n - i:
            break
        ver = payload[i + 4]
        cmd = int.from_bytes(payload[i + 5:i + 9], "big")
        chk = int.from_bytes(payload[i + 13:i + 17], "big")
        frames.append((i, total, ver, cmd, chk))
        i += total
    return frames, payload[i:]


# ---------------------------------------------------------------- 端口探测
def detect_game_ports():
    try:
        import psutil
    except ImportError:                               # pragma: no cover
        return []
    web = {80, 443, 8080, 8443}
    ports = {}
    for proc in psutil.process_iter(["name"]):
        if "seer" not in (proc.info.get("name") or "").lower():
            continue
        try:
            for c in proc.net_connections(kind="tcp"):
                if c.status != psutil.CONN_ESTABLISHED or not c.raddr:
                    continue
                ip, port = c.raddr.ip, c.raddr.port
                if port in web or ip.startswith(("127.", "::1", "192.168.", "10.")):
                    continue
                ports[port] = ports.get(port, 0) + 1
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return sorted(ports, key=lambda p: -ports[p])


# ---------------------------------------------------------------- 主循环
class Conn:
    __slots__ = ("state", "seen", "matched", "mismatched", "first_checked", "mismatch_log")

    def __init__(self):
        self.state = None
        self.seen = 0
        self.matched = 0
        self.mismatched = 0
        self.first_checked = False
        self.mismatch_log = []


def main(argv=None) -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("validate", "takeover"), default="validate")
    ap.add_argument("--port", type=int, default=0, help="0=自动探测")
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)
    LOG = args.log

    ports = [args.port] if args.port else detect_game_ports()
    if not ports:
        out("没探测到游戏服连接：客户端不在游戏里。请先进游戏再跑。")
        flush_log()
        return 5
    flt = " or ".join("tcp.SrcPort == %d or tcp.DstPort == %d" % (p, p) for p in ports)
    out("模式: %s" % args.mode)
    out("端口: %s" % ports)
    out("过滤器: %s" % flt)
    out("时长: %.0f 秒" % args.seconds)

    conns = {}
    carries = {}
    stats = {"c2s_pkts": 0, "c2s_frames": 0, "s2c_pkts": 0, "resets": 0,
             "replaced": 0, "skipped": 0}
    t0 = time.time()
    deadline = t0 + args.seconds
    stop = {"v": False}

    try:
        if pydivert is None:
            raise RuntimeError("缺少 pydivert: pip install pydivert"
                               "（仅接管模式需要）")
        w = pydivert.WinDivert(flt, recalculate_checksums=True)
        w.open()
    except OSError as e:
        out("WinDivert 打开失败: %s（需要管理员）" % e)
        flush_log()
        return 3

    def watchdog():
        while not stop["v"]:
            time.sleep(0.2)
            if time.time() > deadline:
                try:
                    w.close()
                except Exception:                     # noqa: BLE001
                    pass
                return

    threading.Thread(target=watchdog, daemon=True).start()

    try:
        while True:
            pkt = w.recv()
            if pkt is None:
                break
            payload = bytes(pkt.payload or b"")
            is_c2s = pkt.dst_port in ports
            if not payload:
                w.send(pkt)
                continue

            if is_c2s:
                stats["c2s_pkts"] += 1
                key = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)
                conn = conns.setdefault(key, Conn())
                carry = carries.get(key, b"")
                buf = carry + payload
                frames, tail = split_frames(buf)
                carries[key] = tail if len(tail) <= 64 * 1024 else b""
                if not frames:
                    w.send(pkt)
                    continue
                newbuf = bytearray(payload)
                base = len(carry)          # buf 中 payload 的起点
                changed = False
                for (off, total, ver, cmd, chk) in frames:
                    stats["c2s_frames"] += 1
                    body = buf[off + 17:off + total]
                    if cmd <= 1000:
                        continue            # 不推进、不校验
                    if conn.state is None:
                        conn.state = chk     # 种子
                        conn.first_checked = True
                        continue
                    expect = next_checksum(conn.state, cmd, body)
                    if expect == chk:
                        conn.matched += 1
                    else:
                        conn.mismatched += 1
                        if len(conn.mismatch_log) < 12:
                            conn.mismatch_log.append({
                                "cmd": cmd, "body_len": len(body),
                                "expect": expect, "actual": chk,
                            })
                    if args.mode == "takeover" and ver in VALID_VERSIONS:
                        # 只替换落在本包内的帧（跨包的帧先跳过，保守）
                        start = off - base
                        if start >= 0 and start + total <= len(newbuf):
                            if expect == chk:
                                pass       # 一致就无需改
                            else:
                                newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                                stats["replaced"] += 1
                                changed = True
                    conn.state = expect if args.mode == "takeover" else chk
                if changed:
                    pkt.payload = bytes(newbuf)
                w.send(pkt)
            else:
                stats["s2c_pkts"] += 1
                frames, _tail = split_frames(payload)
                for (off, total, ver, cmd, chk) in frames:
                    if cmd in RESET_CMDS:
                        # 服务端响应会把客户端状态重置为响应里的 @13
                        for key, conn in conns.items():
                            if key[2] == pkt.src_addr and key[3] == pkt.src_port:
                                conn.state = chk
                        stats["resets"] += 1
                w.send(pkt)
    except (OSError, AttributeError) as e:
        out("收包循环结束: %s" % type(e).__name__)
    finally:
        stop["v"] = True
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass

    out("")
    out("统计: C2S 包 %d / 帧 %d, S2C 包 %d, 重置 %d, 替换 %d"
        % (stats["c2s_pkts"], stats["c2s_frames"], stats["s2c_pkts"],
           stats["resets"], stats["replaced"]))
    total_m = sum(c.matched for c in conns.values())
    total_x = sum(c.mismatched for c in conns.values())
    checked = total_m + total_x
    if checked:
        rate = total_m * 100.0 / checked
        out("逐包校验: 一致 %d / 不一致 %d => 一致率 %.2f%%" % (total_m, total_x, rate))
        if rate >= 99.99:
            out("结论: 我们的公式与客户端**逐包完全一致**，接管层可用")
        else:
            out("结论: 存在不一致，接管层还不能用于改写（下面是样本）")
            shown = 0
            for key, c in conns.items():
                for e in c.mismatch_log:
                    if shown >= 8:
                        break
                    out("   不一致: cmd=%d 正文%d 字节 期望 %d 实际 %d"
                        % (e["cmd"], e["body_len"], e["expect"], e["actual"]))
                    shown += 1
    else:
        out("没有可校验的帧（可能帧跨包、或没有 cmd>1000 的上行流量）")
    flush_log()
    return 0


if __name__ == "__main__":
    sys.exit(main())
