# -*- coding: utf-8 -*-
"""在历史抓包中寻找 Flash 游戏会话的 S2C 初始化帧（固定 KEY 可解的大 1001 帧）。

用法: python scan_hist_flash_init.py [capture_glob]
默认扫描 C:/pktcap 下所有 capture_* 目录的 txt。
"""
import glob
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

# 两种行格式：
#  A) [ts] C2S 1.2.3.4:port → 5.6.7.8:port | N 字节 | hex
#  B) [ts] C2S 1.2.3.4:port -> 5.6.7.8:port | N | hex
RX_A = re.compile(
    r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*(?:字节)?\s*\|\s*([0-9a-fA-F]*)")
SEER_PREFIX = ("101.", "111.", "124.", "175.", "106.", "49.", "116.")


def is_seer(ip):
    return ip.startswith(SEER_PREFIX)


def main():
    pat = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\capture_*\*.txt"
    files = glob.glob(pat)
    print("files", len(files))
    for path in files:
        try:
            conns = {}
            with open(path, "rb") as f:
                for raw in f:
                    m = RX_A.search(raw.decode("utf-8", "replace"))
                    if not m:
                        continue
                    ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
                    if not (is_seer(ip1) or is_seer(ip2)):
                        continue
                    if int(p1) in (80, 443, 1863, 1864) or int(p2) in (80, 443, 1863, 1864):
                        continue
                    try:
                        data = bytes.fromhex(hx)
                    except ValueError:
                        continue
                    key = (ip1, p1, ip2, p2) if is_seer(ip2) else (ip2, p2, ip1, p1)
                    conns.setdefault(key, {"c2s": bytearray(), "s2c": bytearray()})
                    if is_seer(ip2):      # 本地→服务器
                        conns[key]["c2s"] += data
                    else:
                        conns[key]["s2c"] += data
            for key, c in conns.items():
                if len(c["s2c"]) < 400 or len(c["c2s"]) < 100:
                    continue
                s2c = bytes(c["s2c"])
                hits = []
                for pos in range(0, min(len(s2c) - 5, 5000)):
                    ln = int.from_bytes(s2c[pos:pos + 4], "big")
                    if not (5 <= ln <= 200000) or pos + ln > len(s2c):
                        continue
                    try:
                        pt = fc.m_decrypt(s2c[pos + 4:pos + ln], fc.KEY)
                    except Exception:
                        continue
                    if pt and pt[0] == 0x3E:
                        cmd = int.from_bytes(pt[1:5], "big")
                        if cmd < 200000:
                            hits.append((pos, ln, cmd, len(pt) - 13))
                big = [h for h in hits if h[3] > 1000]
                if big or len(hits) >= 3:
                    print("%s | conn %s | s2c=%d c2s=%d hits=%d big=%s" % (
                        path.split("\\")[-2] + "/" + path.split("\\")[-1],
                        key, len(s2c), len(c["c2s"]), len(hits),
                        [(h[1], h[2], h[3]) for h in big[:4]]))
        except OSError:
            continue
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
