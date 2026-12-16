# -*- coding: utf-8 -*-
"""全量扫描历史抓包，寻找 C2S 2306(PET_CURE)/2310(PET_ONE_CURE) 等治疗命令样本。"""
import glob
import hashlib
import os
import sys
from collections import Counter

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import flash_crypto as fc  # noqa: E402
import analyze_41635_deep as AD  # noqa: E402

INTEREST = {2306, 2310, 2406, 2305, 2308, 2312, 2314, 2315}
RX = AD.RX


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def scan_file(path, max_mb=60):
    try:
        if os.path.getsize(path) > max_mb * 1024 * 1024:
            return None
    except OSError:
        return None
    buckets = {}
    try:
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
                buckets.setdefault((d, p1, p2), bytearray()).extend(data)
    except OSError:
        return None
    # 本地端口：C2S 的 p1 / S2C 的 p2 相同
    ports = set()
    for (d, p1, p2) in buckets:
        if d == "C2S":
            ports.add(p1)
    for port in ports:
        c2s = buckets.get(("C2S", port, None))
    # 重组端口对
    pairs = set((p1, p2) for (d, p1, p2) in buckets if d == "C2S")
    for (p1, p2) in pairs:
        c2s = bytes(buckets.get(("C2S", p1, p2), b""))
        s2c = bytes(buckets.get(("S2C", p2, p1), b""))
        if not c2s or not s2c:
            continue
        init = None
        for pt in AD.split(s2c, fc.KEY):
            if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
                init = pt
                break
        if not init:
            continue
        body = init[13:]
        uid = int.from_bytes(body[:4], "big")
        seed = int.from_bytes(body[-4:], "big")
        key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
        hits = []
        for pt in AD.split(c2s, key):
            cmd = int.from_bytes(pt[1:5], "big")
            if cmd in INTEREST:
                hits.append((cmd, pt[13:]))
        if hits:
            return (uid, (p1, p2), hits)
    return None


def main():
    roots = [r"C:\pktcap"]
    files = []
    for root, _dirs, names in os.walk(roots[0]):
        for n in names:
            if n.endswith(".txt") and ("sniff" in n.lower() or "game_" in n.lower()
                                       or n.startswith("capture")):
                files.append(os.path.join(root, n))
    files = sorted(set(files))
    print("候选抓包文件: %d" % len(files))
    found = 0
    cmds = Counter()
    for i, path in enumerate(files, 1):
        res = scan_file(path)
        if not res:
            continue
        uid, pair, hits = res
        print("\n命中: %s  uid=%08X 方向对=%s" % (path, uid, pair))
        for cmd, b in hits[:12]:
            cmds[cmd] += 1
            print("  C2S %d len=%d body=%s" % (cmd, len(b), b.hex()[:120]))
        found += 1
        if found >= 20:
            break
    print("\n命令计数:", dict(cmds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
