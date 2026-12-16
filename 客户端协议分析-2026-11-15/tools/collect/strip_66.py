# -*- coding: utf-8 -*-
"""验证：0x66 是否是填充字节，剥离后看真实数据。"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load_frames():
    d = open(CAP, "rb").read()
    pos = 0
    recs = []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        recs.append((di, d[pos:pos + ln]))
        pos += ln
    out = []
    for di, p in recs:
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append((di, p[i + 4:i + fl]))
                i += fl
            else:
                break
    return out


def main():
    fr = load_frames()
    print("帧数:", len(fr))

    # 1) 单字节频率
    print("\n" + "=" * 76)
    print("一、单字节频率 TOP 20")
    print("=" * 76)
    c = Counter()
    for _d, f in fr:
        c.update(f)
    total = sum(c.values())
    for b, n in c.most_common(20):
        print("  0x%02x (%s) : %6d  %.2f%%"
              % (b, format(b, "08b"), n, 100.0 * n / total))

    # 2) 看 0x66 前后关系
    print("\n" + "=" * 76)
    print("二、0x66 的上下文（前一个字节 → 0x66 → 后一个字节）")
    print("=" * 76)
    ctx = Counter()
    for _d, f in fr:
        for i in range(1, len(f) - 1):
            if f[i] == 0x66:
                ctx[(f[i - 1], f[i + 1])] += 1
    for (a, b), n in ctx.most_common(15):
        print("  0x%02x -> 0x66 -> 0x%02x  x%d" % (a, b, n))

    # 3) 剥离 0x66 后的数据
    print("\n" + "=" * 76)
    print("三、剥离 0x66 后的帧")
    print("=" * 76)
    for di, f in fr[:8]:
        stripped = bytes(x for x in f if x != 0x66)
        print("  %s 原(%d): %s" % ("UP" if di == 1 else "DN", len(f), f.hex()))
        print("     剥离后(%d): %s" % (len(stripped), stripped.hex()))
        # 非打印字符显示为 .
        print("     asc: %s" % "".join(
            chr(x) if 32 <= x < 127 else "." for x in stripped))

    # 4) 剥离后熵
    import math
    def entropy(b):
        if not b:
            return 0
        cc = Counter(b)
        n = len(b)
        return -sum((v / n) * math.log2(v / n) for v in cc.values())

    print("\n" + "=" * 76)
    print("四、剥离 0x66 后的熵")
    print("=" * 76)
    allstripped = b""
    for _d, f in fr:
        allstripped += bytes(x for x in f if x != 0x66)
    print("  剥离后熵: %.3f" % entropy(allstripped))
    c2 = Counter(allstripped)
    print("  剥离后字节种类: %d" % len(c2))
    for b, n in c2.most_common(15):
        print("    0x%02x : %d" % (b, n))


if __name__ == "__main__":
    main()
