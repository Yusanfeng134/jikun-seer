# -*- coding: utf-8 -*-
"""分别分析上行和下行的帧结构（可能不同）。"""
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


def try_cut(stream, maxlen=4000):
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
    us = b"".join(ups)
    ds = b"".join(downs)

    print("=" * 74)
    print("上行流分析")
    print("=" * 74)
    uf, ubad = try_cut(us)
    print("  总字节: %d, 帧数: %d, 坏字节: %d" % (len(us), len(uf), ubad))
    print("  覆盖率: %.1f%%"
          % (100.0 * sum(4 + len(f) for f in uf) / max(1, len(us))))

    print("\n" + "=" * 74)
    print("下行流分析")
    print("=" * 74)
    df, dbad = try_cut(ds)
    print("  总字节: %d, 帧数: %d, 坏字节: %d" % (len(ds), len(df), dbad))
    print("  覆盖率: %.1f%%"
          % (100.0 * sum(4 + len(f) for f in df) / max(1, len(ds))))

    # 下行坏字节率高，看看前 200 字节的实际结构
    print("\n" + "=" * 74)
    print("下行流前 200 字节")
    print("=" * 74)
    print(ds[:200].hex())

    print("\n" + "=" * 74)
    print("下行流逐位置尝试切帧（前 30 个）")
    print("=" * 74)
    i = 0
    n = 0
    while i + 4 <= len(ds) and n < 30:
        fl = struct.unpack(">I", ds[i:i + 4])[0]
        ok = 4 <= fl <= 4000 and i + fl <= len(ds)
        print("  @%-6d len=%-6d %s  cmd=0x%02x"
              % (i, fl, "OK" if ok else "BAD",
                 ds[i + 4] if i + 4 < len(ds) else 0))
        if not ok:
            i += 1
            continue
        i += fl
        n += 1

    # 尝试用 2 字节长度头
    print("\n" + "=" * 74)
    print("尝试：2 字节长度头")
    print("=" * 74)
    i = 0
    n = 0
    frames2 = []
    while i + 2 <= len(ds) and n < 15:
        fl = struct.unpack(">H", ds[i:i + 2])[0]
        ok = 2 <= fl <= 4000 and i + fl <= len(ds)
        print("  @%-6d len2=%-6d %s  next=0x%02x"
              % (i, fl, "OK" if ok else "BAD",
                 ds[i + 2] if i + 2 < len(ds) else 0))
        if not ok:
            i += 1
            continue
        frames2.append(ds[i + 2:i + fl])
        i += fl
        n += 1

    if frames2:
        print("\n  2字节头帧数: %d" % len(frames2))
        c = Counter((len(f), f[0]) for f in frames2 if f)
        for (ln, cmd), cnt in sorted(c.items())[:15]:
            print("    len=%-4d cmd=0x%02x x%d" % (ln, cmd, cnt))


if __name__ == "__main__":
    main()
