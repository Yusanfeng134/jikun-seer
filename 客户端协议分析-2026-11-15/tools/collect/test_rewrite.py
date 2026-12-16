"""内容改写证明：把某个 C2S 命令的正文改掉，重算校验字，看服务端是否照常应答。

这是「半自动 BP」的最后一块地基：
  * 校验字接管        -> 已验证 100%
  * 同长度改正文      -> 本脚本验证

做法：截第一个匹配命令的 C2S 帧，改正文最后 1 字节（或指定字节），用接管层重算 @13，
放行；然后观察 10 秒：服务端是否回包、是否 FIN/RST、后续上行是否还正常。

安全：
  * 只改 1 个命令的 1 个包，长度不变；
  * 其余包全部原样放行；
  * 看门狗硬超时。

用法（管理员，在游戏内）：
    python test_rewrite.py --cmd 45963 --log C:\\pktcap\\rewrite.log
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time

sys.path.insert(0, __file__.rsplit("\\", 1)[0])

try:
    import pydivert
except ImportError:                                   # pragma: no cover
    print("缺少 pydivert")
    sys.exit(2)

from relay_checksum import (detect_game_ports, next_checksum,  # noqa: E402
                            split_frames)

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


def main(argv=None) -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--cmd", type=int, default=45963)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--wait", type=float, default=45.0)
    ap.add_argument("--after", type=float, default=10.0)
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)
    LOG = args.log

    ports = [args.port] if args.port else detect_game_ports()
    if not ports:
        out("客户端不在游戏里（没有游戏服连接）")
        flush_log()
        return 5
    flt = " or ".join("tcp.SrcPort == %d or tcp.DstPort == %d" % (p, p) for p in ports)
    out("端口: %s  目标命令: %d" % (ports, args.cmd))

    state = {"conn_state": {}, "carry": {}, "done": False, "tamper": None,
             "tamper_at": None, "s2c_after": [], "fin": 0, "rst": 0, "rewritten": 0}
    deadline = time.time() + args.wait

    try:
        w = pydivert.WinDivert(flt, recalculate_checksums=True)
        w.open()
    except OSError as e:
        out("WinDivert 打开失败: %s" % e)
        flush_log()
        return 3

    def watchdog():
        while not state["done"]:
            time.sleep(0.2)
            limit = deadline if state["tamper_at"] is None else state["tamper_at"] + args.after
            if time.time() > limit:
                out("看门狗触发")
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
            if pkt.tcp and (pkt.tcp.fin or pkt.tcp.rst) and not is_c2s:
                state["fin" if pkt.tcp.fin else "rst"] += 1
                out("!! 服务端 %s" % ("FIN" if pkt.tcp.fin else "RST"))
            if not payload:
                w.send(pkt)
                continue

            if not is_c2s:
                if state["tamper_at"] is not None:
                    frames, _ = split_frames(payload)
                    for (off, total, ver, cmd, chk) in frames:
                        state["s2c_after"].append({"t": round(time.time() - state["tamper_at"], 2),
                                                   "cmd": cmd, "len": total})
                w.send(pkt)
                continue

            key = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)
            carry = state["carry"].get(key, b"")
            buf = carry + payload
            frames, tail = split_frames(buf)
            state["carry"][key] = tail if len(tail) <= 65536 else b""
            if not frames:
                w.send(pkt)
                continue

            newbuf = bytearray(payload)
            base = len(carry)
            changed = False
            for (off, total, ver, cmd, chk) in frames:
                body = buf[off + 17:off + total]
                conn_state = state["conn_state"].get(key)
                if cmd <= 1000:
                    continue
                if conn_state is None:
                    state["conn_state"][key] = chk
                    continue
                expect = next_checksum(conn_state, cmd, body)
                if (state["tamper_at"] is None and cmd == args.cmd
                        and total - 17 >= 4 and ver in (0x31, 0x3E)):
                    start = off - base
                    if 0 <= start and start + total <= len(newbuf):
                        body_off = start + 17
                        old_val = newbuf[start + total - 1]
                        newbuf[start + total - 1] = (old_val ^ 0x01) & 0xFF
                        new_body = bytes(buf[off + 17:off + total - 1]) + \
                            bytes([newbuf[start + total - 1]])
                        new_chk = next_checksum(conn_state, cmd, new_body)
                        newbuf[start + 13:start + 17] = new_chk.to_bytes(4, "big")
                        state["tamper"] = {
                            "cmd": cmd, "len": total, "body_len": total - 17,
                            "last_byte_old": old_val,
                            "last_byte_new": newbuf[start + total - 1],
                            "old_checksum": chk, "new_checksum": new_chk,
                        }
                        state["tamper_at"] = time.time()
                        state["rewritten"] += 1
                        changed = True
                        out(">>> 已改写: cmd=%d 正文末字节 %d->%d, 校验字 %d->%d"
                            % (cmd, old_val, newbuf[start + total - 1], chk, new_chk))
                        state["conn_state"][key] = new_chk
                        continue
                state["conn_state"][key] = expect if state["rewritten"] else chk
            if changed:
                pkt.payload = bytes(newbuf)
            w.send(pkt)
    except (OSError, AttributeError) as e:
        out("循环结束: %s" % type(e).__name__)
    finally:
        state["done"] = True
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass

    out("")
    if not state["tamper"]:
        out("没有找到 cmd=%d 的上行帧，未做改写" % args.cmd)
        flush_log()
        return 4
    out("改写详情: %s" % json.dumps(state["tamper"], ensure_ascii=False))
    out("改写后 %d 秒内下行帧: %d 个" % (args.after, len(state["s2c_after"])))
    for e in state["s2c_after"][:8]:
        out("   +%.2fs cmd=%s len=%d" % (e["t"], e["cmd"], e["len"]))
    out("服务端 FIN=%d RST=%d" % (state["fin"], state["rst"]))
    out("")
    if state["fin"] or state["rst"]:
        out("判定: 改写后被断开 -> 该命令的正文也被校验，且我们的改法不合法")
    elif state["s2c_after"]:
        out("判定: 改写后仍有下行、未断开 -> **同长度改正文可行**（半自动 BP 的地基成立）")
    else:
        out("判定: 无法确定（改写后没有下行）")
    flush_log()
    return 0


if __name__ == "__main__":
    sys.exit(main())
