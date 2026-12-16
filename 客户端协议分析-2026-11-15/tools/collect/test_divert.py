"""WinDivert 可行性验证（只读，必须放行）。

作用：验证能否在**不注入客户端进程**的前提下，于本机网络层截获 1201/1212 的包。
这是"本地包拦截改写"路线的前提——它同时能解决两件事：
  1. 自动操作（改写要发的包）
  2. 验证服务端是否强校验校验字（改 1 字节重放）

安全设计：
  * 只截获、立刻 send() 放行，绝不修改、绝不丢弃；
  * 有硬超时（默认 8 秒），到期必退出；
  * 只按端口过滤（1201/1212），不碰其它流量。

用法（必须管理员）：
    python test_divert.py --log C:\\pktcap\\divert.log
"""

from __future__ import annotations

import argparse
import sys
import time

try:
    import pydivert
except ImportError:                                   # pragma: no cover
    print("缺少 pydivert，请先 pip install pydivert")
    sys.exit(2)

LINES = []
LOG_PATH = ""


def out(msg):
    print(msg, flush=True)
    LINES.append(msg)


def flush_log():
    if not LOG_PATH:
        return
    try:
        with open(LOG_PATH, "w", encoding="utf-8") as fh:
            fh.write("\n".join(LINES) + "\n")
    except OSError:
        pass


def main(argv=None) -> int:
    global LOG_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=8)
    ap.add_argument("--ports", default="1201,1212")
    ap.add_argument("--show", type=int, default=3)
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)
    LOG_PATH = args.log

    ports = [int(x) for x in args.ports.split(",") if x.strip()]
    parts = []
    for pt in ports:
        parts.append("tcp.SrcPort == %d" % pt)
        parts.append("tcp.DstPort == %d" % pt)
    flt = " or ".join(parts)

    out("过滤器: %s" % flt)
    out("管理员: %s" % _is_admin())
    t0 = time.time()
    count = 0
    total = 0
    shown = 0
    try:
        with pydivert.WinDivert(flt) as w:
            out("已打开 WinDivert 句柄（等待流量…）")
            while time.time() - t0 < args.seconds:
                pkt = w.recv()
                if pkt is None:
                    break
                count += 1
                raw = pkt.raw or b""
                total += len(raw)
                if shown < args.show:
                    shown += 1
                    payload = bytes(pkt.payload or b"")
                    out("  %s:%d -> %s:%d  payload %d 字节  %s"
                        % (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port,
                           len(payload), payload[:28].hex()))
                w.send(pkt)
    except OSError as e:
        out("打开 WinDivert 失败：%s" % e)
        out("（通常意味着没有管理员权限，或驱动被安全软件拦截）")
        flush_log()
        return 3

    dt = max(time.time() - t0, 0.001)
    out("")
    out("截获 %d 个包 / %d 字节，用时 %.1f 秒（%.1f 包/秒）"
        % (count, total, dt, count / dt))
    if count == 0:
        out("0 个包：可能此刻没有该端口流量，或没有权限")
        flush_log()
        return 4
    out("WinDivert 可用：能在不注入进程的情况下读+放行这些包")
    flush_log()
    return 0


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:                                 # noqa: BLE001
        return False


if __name__ == "__main__":
    sys.exit(main())
