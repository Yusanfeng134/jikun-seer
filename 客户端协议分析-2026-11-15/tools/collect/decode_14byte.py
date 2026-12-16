# -*- coding: utf-8 -*-
"""解出偏移 4-6 的技能编码。

14 字节帧结构：
  9e bdb58c [A][B][C] a3e066 [D][E][F] e0

  A/B/C 在锚点前，D/E/F 在锚点后
  每字节 = [高4位数据][低4位标记]

统计 A/B/C 的数据 nibble，尝试还原技能值。
"""
import struct
from collections import Counter, defaultdict

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load14():
    d = open(CAP, "rb").read()
    pos = 0
    ups = []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        if di == 1:
            ups.append(d[pos:pos + ln])
        pos += ln
    fs = []
    for q in ups:
        i = 0
        while i + 4 <= len(q):
            fl = struct.unpack(">I", q[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(q):
                fs.append(q[i + 4:i + fl])
                i += fl
            else:
                break
    return [f for f in fs if len(f) == 14]


def main():
    fs = load14()
    print("14 字节帧: %d" % len(fs))

    print("\n" + "=" * 78)
    print("一、偏移 4/5/6 的完整组合（业务数据）")
    print("=" * 78)
    combos = Counter((f[4], f[5], f[6]) for f in fs)
    print("  唯一组合: %d" % len(combos))
    for c, n in combos.most_common(20):
        print("    偏移4=%02x 偏移5=%02x 偏移6=%02x  x%d"
              % (c[0], c[1], c[2], n))

    print("\n" + "=" * 78)
    print("二、偏移 10/11/12 的完整组合（锚点后）")
    print("=" * 78)
    combos2 = Counter((f[10], f[11], f[12]) for f in fs)
    print("  唯一组合: %d" % len(combos2))
    for c, n in combos2.most_common(20):
        print("    偏移10=%02x 偏移11=%02x 偏移12=%02x  x%d"
              % (c[0], c[1], c[2], n))

    print("\n" + "=" * 78)
    print("三、每字节的数据 nibble（高4位）与标记 nibble（低4位）")
    print("=" * 78)
    for pos in (4, 5, 6):
        vals = Counter(f[pos] >> 4 for f in fs)
        tags = Counter(f[pos] & 0xF for f in fs)
        print("\n  偏移 %d:" % pos)
        print("    数据(高4位): %s"
              % ", ".join("%x:%d" % (k, v) for k, v in vals.most_common()))
        print("    标记(低4位): %s"
              % ", ".join("%x:%d" % (k, v) for k, v in tags.most_common()))

    print("\n" + "=" * 78)
    print("四、尝试：偏移 4-6 的数据 nibble = 12 位值")
    print("=" * 78)
    print("  hex      A B C  12bit   低8bit  低10bit")
    for c, n in combos.most_common(20):
        A = c[0] >> 4
        B = c[1] >> 4
        C = c[2] >> 4
        v = (A << 8) | (B << 4) | C
        print("  %02x%02x%02x  %x %x %x   %4d    %3d    %4d"
              % (c[0], c[1], c[2], A, B, C, v, v & 0xFF, v & 0x3FF))

    print("\n" + "=" * 78)
    print("五、按偏移 6 分组（偏移 6 变化最多=26种）")
    print("=" * 78)
    by6 = defaultdict(Counter)
    for f in fs:
        by6[f[6]][(f[4], f[5])] += 1
    for k in sorted(by6, key=lambda x: -sum(by6[x].values()))[:12]:
        pairs = by6[k]
        print("  偏移6=%02x (高=%x 低=%x): %d 帧, 前对=%s"
              % (k, k >> 4, k & 0xF, sum(pairs.values()),
                 ["%02x%02x" % p for p, _ in pairs.most_common(3)]))


if __name__ == "__main__":
    main()
