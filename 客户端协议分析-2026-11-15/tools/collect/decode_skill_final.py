# -*- coding: utf-8 -*-
"""精确还原技能 ID 编码：combo (1,0,3,4) 命中 17 次。

映射：
  nib = [B0>>4, B1>>4, B1&0xF, B2>>4, B2&0xF]
  value = (nib[1] << 12) | (nib[0] << 8) | (nib[3] << 4) | nib[4]

               B1高4        B0高4       B2高4      B2低4
  = (B1>>4)<<12 | (B0>>4)<<8 | (B2>>4)<<4 | (B2&0xF)

验证并找出所有唯一值。
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"
KNOWN_SKILLS = {28435, 28436, 36842, 36846, 16961, 23836, 16959,
                38393, 29351, 38008, 38009, 38010, 37512, 37513,
                32929, 38391, 38392, 38423, 29251, 25898, 25899,
                31577, 31581, 31582, 25679, 28973, 37809}


def load():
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
    return fs


def decode(s):
    """combo (1,0,3,4)"""
    b0, b1, b2 = s[0], s[1], s[2]
    return ((b1 >> 4) << 12) | ((b0 >> 4) << 8) | ((b2 >> 4) << 4) | (b2 & 0xF)


def main():
    fs = load()
    samples = []
    for f in fs:
        idx = f.find(b"\xa3\xe0\x66")
        if idx < 0:
            continue
        after = f[idx + 3:idx + 6]
        if len(after) == 3:
            samples.append(after)

    print("样本数: %d" % len(samples))

    print("\n" + "=" * 76)
    print("一、用 combo (1,0,3,4) 解码所有样本")
    print("=" * 76)
    print("  hex     B0  B1  B2   解码值  命中?")
    c = Counter(samples)
    values = []
    for s, n in c.most_common(30):
        v = decode(s)
        m = "★技能" if v in KNOWN_SKILLS else ""
        values.append((v, s, n))
        print("  %s  %02x  %02x  %02x  %6d  x%-3d %s"
              % (s.hex(), s[0], s[1], s[2], v, n, m))

    print("\n" + "=" * 76)
    print("二、所有唯一解码值（排序）")
    print("=" * 76)
    uniq = sorted(set(decode(s) for s in samples))
    print("  唯一值 %d 个:" % len(uniq))
    for v in uniq:
        m = " ★" if v in KNOWN_SKILLS else ""
        print("    %6d (0x%04x)%s" % (v, v, m))

    print("\n" + "=" * 76)
    print("三、解码值的出现顺序（前 60）")
    print("=" * 76)
    for i, s in enumerate(samples[:60], 1):
        print("%5d" % decode(s), end="")
        if i % 10 == 0:
            print()

    # 尝试其他变体
    print("\n" + "=" * 76)
    print("四、尝试变体：加上 B1 低4位（5 nibble -> 20bit）")
    print("=" * 76)
    for s, n in c.most_common(12):
        b0, b1, b2 = s[0], s[1], s[2]
        v5 = ((b1 >> 4) << 16) | ((b0 >> 4) << 12) | ((b1 & 0xF) << 8) \
            | ((b2 >> 4) << 4) | (b2 & 0xF)
        print("  %s -> 20bit=%6d  低16=%6d  低13=%5d"
              % (s.hex(), v5, v5 & 0xFFFF, v5 & 0x1FFF))


if __name__ == "__main__":
    main()
