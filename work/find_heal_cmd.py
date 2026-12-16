# -*- coding: utf-8 -*-
"""分析现有真实抓包的 C2S 命令直方图，寻找“回血/用药/治疗”候选命令。"""
import hashlib
import sys
from collections import Counter

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import flash_crypto as fc  # noqa: E402
import analyze_41635_deep as AD  # noqa: E402


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else \
        r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    port = sys.argv[2] if len(sys.argv) > 2 else "5302"
    RX = AD.RX
    c2s = bytearray()
    s2c = bytearray()
    with open(path, "rb") as f:
        for line in f:
            m = RX.search(line.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            if d == "C2S" and p1 == port:
                c2s += data
            elif d == "S2C" and p2 == port:
                s2c += data
    init = None
    for pt in AD.split(bytes(s2c), fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("no init")
        return 1
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    frames = []
    buf = bytearray(bytes(c2s))
    while len(buf) >= 4:
        ln = int.from_bytes(buf[:4], "big")
        if ln < 17 or len(buf) < ln:
            break
        try:
            pt = fc.m_decrypt(bytes(buf[4:ln]), key)
        except Exception:
            break
        del buf[:ln]
        frames.append((int.from_bytes(pt[1:5], "big"), pt[13:]))
    cnt = Counter(c for c, _ in frames)
    print("C2S 帧数: %d" % len(frames))
    print("命令直方图:", cnt.most_common(40))
    print("\n可能相关的帧（2406 用药 / 20xx 世界 / 23xx 背包）：")
    for c, b in frames:
        if c in (2406, 2407, 2100, 2101, 2001, 2002, 2003, 2004, 2301, 2303, 2304,
                 2305, 2306, 2307, 2308, 2309, 2310, 47136):
            print("  cmd=%d len=%d body=%s" % (c, len(b), b.hex()[:80]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
