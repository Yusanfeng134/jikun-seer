# -*- coding: utf-8 -*-
"""解码 a3e066 之后的 3 字节数据 → 技能 ID。

结构：
  a3 e0 66 | [B0][B1][B2] | e0 | 9ebdb58c

B0 的低 4 位恒为 6 → B0 = [数据A:4bit][0110]
B1 = [数据B:4bit][数据C:4bit]
B2 = [数据D:4bit][数据E:4bit]

可能的数据布局：
  A<<16 | B<<12 | C<<8 | D<<4 | E    (5 nibbles = 20bit)
"""
import struct
import os
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"

# 已知技能 ID（来自 seer_cfg 配置）
KNOWN_SKILLS = {
    28435, 28436, 36842, 36846,   # 万里春·北鸟
    16961, 23836, 16959,           # 不动明王
    38393, 29351,                  # 帝录天锋
    38008, 38009, 38010, 37512, 37513,
    32929, 38391, 38392, 38423,
}

# 已知精灵 ID
KNOWN_PETS = {
    4376, 4500, 4648, 4622, 4521, 4510, 4511, 4524, 4445, 3986,
    4163, 3788, 3670, 5000, 3577, 3550, 3291, 4554, 4515, 3613,
}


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


def main():
    fs = load()
    print("帧数:", len(fs))

    # 提取所有 a3e066 之后的 3 字节
    print("\n" + "=" * 76)
    print("一、提取 a3e066 之后的 3 字节数据")
    print("=" * 76)
    samples = []
    for f in fs:
        idx = f.find(b"\xa3\xe0\x66")
        if idx < 0:
            continue
        after = f[idx + 3:idx + 6]
        if len(after) != 3:
            continue
        samples.append(after)
    print("  共 %d 个样本" % len(samples))

    c = Counter(samples)
    print("\n  出现频次:")
    for s, n in c.most_common(15):
        print("    %s  x%d" % (s.hex(), n))

    # 解码
    print("\n" + "=" * 76)
    print("二、位域解码")
    print("=" * 76)
    print("  hex   B0低4  A  B  C  D  E   拼成20bit   低16bit   低13bit")
    results = []
    for s, n in c.most_common(20):
        b0, b1, b2 = s[0], s[1], s[2]
        A = b0 >> 4
        tag = b0 & 0xF
        B = b1 >> 4
        C = b1 & 0xF
        D = b2 >> 4
        E = b2 & 0xF
        v20 = (A << 16) | (B << 12) | (C << 8) | (D << 4) | E
        results.append((s.hex(), tag, A, B, C, D, E, v20, n))
        print("  %s   %x   %x %x %x %x %x   %8d   %6d"
              % (s.hex(), tag, A, B, C, D, E, v20, v20 & 0xFFFF))

    # 检查低4位是否恒定
    print("\n" + "=" * 76)
    print("三、B0 低 4 位分布（验证是否恒定）")
    print("=" * 76)
    tags = Counter(s[0] & 0xF for s in samples)
    for t, n in tags.most_common():
        print("  0x%x : %d" % (t, n))

    # 尝试与已知技能/精灵匹配
    print("\n" + "=" * 76)
    print("四、与已知技能/精灵 ID 匹配")
    print("=" * 76)
    found = False
    for hx, tag, A, B, C, D, E, v20, n in results:
        cands = {
            "20bit": v20,
            "低16": v20 & 0xFFFF,
            "低13": v20 & 0x1FFF,
            "低12": v20 & 0xFFF,
            "反向20": (E << 16) | (D << 12) | (C << 8) | (B << 4) | A,
        }
        for name, v in cands.items():
            if v in KNOWN_SKILLS:
                print("  技能命中！%s  %s -> %s = %d"
                      % (hx, name, "技能", v))
                found = True
            if v in KNOWN_PETS:
                print("  精灵命中！%s  %s -> %s = %d"
                      % (hx, name, "精灵", v))
                found = True
    if not found:
        print("  未直接命中，需要更多样本或不同解码方式")

    # 展示更长的上下文
    print("\n" + "=" * 76)
    print("五、含 a3e066 帧的完整结构（前 12 个）")
    print("=" * 76)
    n = 0
    for f in fs:
        idx = f.find(b"\xa3\xe0\x66")
        if idx < 0:
            continue
        n += 1
        if n > 12:
            break
        print("  len=%2d  %s" % (len(f), f.hex()))
        print("         a3e066 在偏移 %d，后 3 字节 = %s"
              % (idx, f[idx + 3:idx + 6].hex()))


if __name__ == "__main__":
    main()
