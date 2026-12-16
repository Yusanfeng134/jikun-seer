# -*- coding: utf-8 -*-
"""捕获完整真实客户端会话（含登录帧）——等你登录雷小伊时运行。

用法（管理员）：
  C:\\py312\\python.exe C:\\pktcap\\capture_real_login.py [秒数]

输出：C:\\pktcap\\capture_real_login\\sniff_<时间>.txt
然后运行：C:\\py312\\python.exe C:\\pktcap\\analyze_real_login.py
"""
import datetime
import io
import os
import sys
import time

try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace", line_buffering=True)
except Exception:                                   # noqa: BLE001
    pass

import pydivert                                      # noqa: E402
from pydivert.consts import Flag                     # noqa: E402

DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 600
OUT = r"E:\seer研究室\work\capture_flash"
os.makedirs(OUT, exist_ok=True)
TS = time.strftime("%Y%m%d_%H%M%S")
F = os.path.join(OUT, "sniff_%s.txt" % TS)

FILTERS = [
    ("ALL_TCP", "tcp"),
]


def main():
    print("=" * 74)
    print("捕获完整真实客户端会话（%d 秒）" % DURATION)
    print("=" * 74)
    w = None
    fname = None
    for mode in ("SNIFF", "INTERCEPT"):
        for name, flt in FILTERS:
            try:
                w = (pydivert.WinDivert(flt, flags=Flag.SNIFF) if mode == "SNIFF"
                     else pydivert.WinDivert(flt))
                w.open()
                fname = "%s/%s" % (mode, name)
                print("✅ 模式=%s 过滤器=%s" % (mode, name))
                break
            except Exception:                       # noqa: BLE001
                try:
                    w.close()
                except Exception:                   # noqa: BLE001
                    pass
                w = None
        if w:
            break
    if w is None:
        print("❌ 需要管理员权限（pydivert）")
        return 1
    sniff = fname.startswith("SNIFF")
    print("")
    print("👉 现在请用【雷小伊】登录游戏，进 3v3 打一局")
    print("   抓包 %d 秒..." % DURATION)
    print("")
    stats = {"frames": 0, "bytes": 0}
    f = open(F, "w", encoding="utf-8")
    f.write("# %s\n" % fname)
    t0 = time.time()
    last = t0
    try:
        while time.time() - t0 < DURATION:
            try:
                pkt = w.recv()
            except Exception:                       # noqa: BLE001
                break
            if not sniff:
                try:
                    w.send(pkt)
                except Exception:                   # noqa: BLE001
                    pass
            try:
                if not pkt or not pkt.ipv4 or not pkt.tcp:
                    continue
                payload = bytes(pkt.tcp.payload) if pkt.tcp.payload else b""
                if not payload:
                    continue
                sp = pkt.tcp.src_port
                dp = pkt.tcp.dst_port
                direction = "C2S" if sp > dp else "S2C"
                stats["frames"] += 1
                stats["bytes"] += len(payload)
                line = "[%s] %s %s:%d -> %s:%d | %d | %s\n" % (
                    datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], direction,
                    pkt.src_addr, sp, pkt.dst_addr, dp,
                    len(payload), payload.hex())
                f.write(line)
                f.flush()
                now = time.time()
                if now - last >= 5:
                    last = now
                    print("  [%d 秒] %d 段 / %d 字节"
                          % (int(now - t0), stats["frames"], stats["bytes"]))
            except Exception as e2:                 # noqa: BLE001
                if stats.get("writerr", 0) < 3:
                    stats["writerr"] = stats.get("writerr", 0) + 1
                    print("  [帧处理异常] %s" % str(e2)[:100], flush=True)
    except Exception as e:                          # noqa: BLE001
        print("异常: %s" % e)
    finally:
        try:
            w.close()
        except Exception:                           # noqa: BLE001
            pass
        f.close()
    print("")
    print("=" * 74)
    print("完成: %d 段 / %d 字节" % (stats["frames"], stats["bytes"]))
    print("文件: %s" % F)
    print("下一步: C:\\py312\\python.exe C:\\pktcap\\analyze_real_login.py %s" % F)
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
