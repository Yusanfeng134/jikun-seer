# -*- coding: utf-8 -*-
"""分析双向抓包数据：上行 + 下行同时存在。"""
import os
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load():
    d = open(CAP, "rb").read()
    pos = 0
    ups, downs = [], []
    while pos + 3 <= len(d):
        direction = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        pl = d[pos:pos + ln]
        pos += ln
        if direction == 1:
            ups.append(pl)
        else:
            downs.append(pl)
    return ups, downs


def cut_frames(stream, maxlen=2000):
    """按 [长度4][body] 切帧。"""
    out = []
    i = 0
    bad = 0
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if fl < 4 or fl > maxlen or i + fl > len(stream):
            i += 1
            bad += 1
            continue
        out.append(stream[i + 4:i + fl])
        i += fl
    return out, bad


def main():
    ups, downs = load()
    print("=" * 74)
    print("抓包统计")
    print("=" * 74)
    print("  上行 TCP 段: %d, 合并 %d 字节"
          % (len(ups), sum(len(x) for x in ups)))
    print("  下行 TCP 段: %d, 合并 %d 字节"
          % (len(downs), sum(len(x) for x in downs)))

    us = b"".join(ups)
    ds = b"".join(downs)

    uf, ubad = cut_frames(us)
    df, dbad = cut_frames(ds)
    print("  上行帧: %d (坏字节 %d)" % (len(uf), ubad))
    print("  下行帧: %d (坏字节 %d)" % (len(df), dbad))

    print("\n" + "=" * 74)
    print("上行帧：长度 + 首字节分布")
    print("=" * 74)
    c = Counter((len(f), f[0]) for f in uf if f)
    for (ln, cmd), n in sorted(c.items())[:30]:
        print("  len=%-4d cmd=0x%02x  x%d" % (ln, cmd, n))

    print("\n" + "=" * 74)
    print("下行帧：长度 + 首字节分布")
    print("=" * 74)
    c2 = Counter((len(f), f[0]) for f in df if f)
    for (ln, cmd), n in sorted(c2.items())[:30]:
        print("  len=%-4d cmd=0x%02x  x%d" % (ln, cmd, n))

    print("\n" + "=" * 74)
    print("下行帧样例（前 20）")
    print("=" * 74)
    for i, f in enumerate(df[:20], 1):
        print("  [%2d] len=%-4d %s" % (i, len(f), f[:40].hex()))

    print("\n" + "=" * 74)
    print("上行帧样例（前 20）")
    print("=" * 74)
    for i, f in enumerate(uf[:20], 1):
        print("  [%2d] len=%-4d %s" % (i, len(f), f[:40].hex()))


if __name__ == "__main__":
    main()
