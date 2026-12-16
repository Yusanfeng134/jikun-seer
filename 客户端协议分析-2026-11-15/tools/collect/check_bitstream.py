# -*- coding: utf-8 -*-
"""验证：数据是否为 7-bit 位流（每字节最低位是填充/标志）。

假设：所有字节 bit0 = 0（或恒定），实际数据是每字节的高 7 位。
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load():
    d = open(CAP, "rb").read()
    pos = 0
    ups, downs = [], []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        (ups if di == 1 else downs).append(d[pos:pos + ln])
        pos += ln
    return ups, downs


def frames(segs):
    out = []
    for p in segs:
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append(p[i + 4:i + fl])
                i += fl
            else:
                break
    return out


def main():
    ups, downs = load()
    uf = frames(ups)
    df = frames(downs)
    allf = uf + df

    print("=" * 76)
    print("一、统计每个 bit 位的取值分布")
    print("=" * 76)
    for bit in range(8):
        ones = 0
        total = 0
        for f in allf:
            for b in f:
                total += 1
                if b & (1 << bit):
                    ones += 1
        print("  bit%d: 1 占 %.1f%%" % (bit, 100.0 * ones / max(1, total)))

    print("\n" + "=" * 76)
    print("二、如果 bit0 恒为 0，剥离后看数据")
    print("=" * 76)
    for f in allf[:6]:
        shifted = bytes((b >> 1) & 0x7F for b in f)
        print("  原: %s" % f[:24].hex())
        print("  >>1: %s" % shifted[:24].hex())
        print()

    print("=" * 76)
    print("三、bit0 = 0 的字节占比")
    print("=" * 76)
    zero_bit0 = 0
    total = 0
    for f in allf:
        for b in f:
            total += 1
            if not (b & 1):
                zero_bit0 += 1
    print("  总字节 %d, bit0=0 的 %d (%.1f%%)"
          % (total, zero_bit0, 100.0 * zero_bit0 / max(1, total)))

    print("\n" + "=" * 76)
    print("四、按帧类型看 bit0 分布")
    print("=" * 76)
    by = {}
    for f in allf:
        if not f:
            continue
        t = f[0]
        st = by.setdefault(t, [0, 0])
        for b in f:
            st[0] += 1
            if not (b & 1):
                st[1] += 1
    for t in sorted(by, key=lambda x: -by[x][0])[:12]:
        tot, z = by[t]
        print("  类型 0x%02x: %d 字节, bit0=0 占 %.1f%%"
              % (t, tot, 100.0 * z / max(1, tot)))

    print("\n" + "=" * 76)
    print("五、尝试 7-bit 位流解包")
    print("=" * 76)
    # 把每字节 >>1，得到 7 bit，再按 4bit/6bit/8bit 分组试
    for f in allf[:4]:
        if len(f) < 8:
            continue
        bits = []
        for b in f:
            v = (b >> 1) & 0x7F
            for k in range(6, -1, -1):
                bits.append((v >> k) & 1)
        print("\n  帧 len=%d cmd=0x%02x" % (len(f), f[0]))
        print("    原始: %s" % f[:16].hex())
        # 按 4 bit 分组
        nib = []
        for i in range(0, min(len(bits), 64), 4):
            v = 0
            for k in range(4):
                v = (v << 1) | bits[i + k]
            nib.append("%x" % v)
        print("    4bit: %s" % "".join(nib))
        # 按 7 bit
        sev = []
        for i in range(0, min(len(bits), 56), 7):
            v = 0
            for k in range(7):
                v = (v << 1) | bits[i + k]
            sev.append("%02x" % v)
        print("    7bit: %s" % " ".join(sev))


if __name__ == "__main__":
    main()
