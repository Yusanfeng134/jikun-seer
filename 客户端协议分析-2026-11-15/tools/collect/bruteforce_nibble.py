# -*- coding: utf-8 -*-
"""深入：a3e066 之后的 3 字节 = 完整的技能槽信息。

假设：
  B0 = [A:技能槽或类型][6:标记]
  B1 = [B][C]
  B2 = [D][E]

需要找的是：哪个 nibble 组合能映射到已知技能 ID。

已知技能：
  万里春·北鸟: 28435 28436 36842 36846
  不动明王:    16961 23836 16959
  帝录天锋:    38393 29351

测试所有可能的重排组合。
"""
import struct
import itertools
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"
KNOWN_SKILLS = [28435, 28436, 36842, 36846, 16961, 23836, 16959,
                38393, 29351, 38008, 38009, 38010, 37512, 37513,
                32929, 38391, 38392, 38423, 29251, 25898, 25899,
                31577, 31581, 31582, 25679, 28973, 37809]
KNOWN_PETS = [4376, 4500, 4648, 4622, 4521, 4510, 4511, 4524, 4445,
              3986, 4163, 3788, 3670, 5000, 3577, 3550, 3291, 4554]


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


def nibbles(s):
    """3字节 -> 5个数据nibble（B0的高4位）+ 标记。"""
    b0, b1, b2 = s[0], s[1], s[2]
    return [b0 >> 4, b1 >> 4, b1 & 0xF, b2 >> 4, b2 & 0xF]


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

    print("样本数:", len(samples))
    c = Counter(samples)
    print("唯一组合:", len(c))

    print("\n" + "=" * 76)
    print("一、尝试所有 nibble 排列组合，匹配已知 ID")
    print("=" * 76)

    # 所有 5 个 nibble 的排列（120 种），每种按顺序拼成整数
    hits = Counter()
    for perm in itertools.permutations(range(5)):
        ok = 0
        for s in samples:
            nib = nibbles(s)
            v = 0
            for k in perm:
                v = (v << 4) | nib[k]
            if v in KNOWN_SKILLS or v in KNOWN_PETS:
                ok += 1
        if ok > 0:
            hits[perm] = ok

    if hits:
        print("  命中排列（nibble 索引顺序 -> 命中次数）:")
        for perm, n in hits.most_common(10):
            print("    perm=%s  命中 %d 次" % (perm, n))
    else:
        print("  5-nibble 排列全部未命中")

    # 试 4 nibble（去掉 B0 的标记 nibble 后只有 5 个，试各种子集）
    print("\n" + "=" * 76)
    print("二、尝试 4-nibble 子集")
    print("=" * 76)
    hits2 = Counter()
    for size in (3, 4):
        for combo in itertools.permutations(range(5), size):
            ok = 0
            for s in samples:
                nib = nibbles(s)
                v = 0
                for k in combo:
                    v = (v << 4) | nib[k]
                if v in KNOWN_SKILLS or v in KNOWN_PETS:
                    ok += 1
            if ok > 0:
                hits2[combo] = ok
    if hits2:
        for combo, n in hits2.most_common(12):
            print("    combo=%s  命中 %d 次" % (combo, n))
    else:
        print("  未命中")

    # 检查：B0 高4位 是否可能直接就是技能槽
    print("\n" + "=" * 76)
    print("三、B0 高 4 位（A）的取值与频次")
    print("=" * 76)
    avals = Counter(s[0] >> 4 for s in samples)
    for a, n in avals.most_common():
        print("  A=0x%x : %d 次" % (a, n))

    print("\n" + "=" * 76)
    print("四、按 A 分组看 B1/B2")
    print("=" * 76)
    by_a = {}
    for s in samples:
        a = s[0] >> 4
        by_a.setdefault(a, Counter())[s[1:3].hex()] += 1
    for a in sorted(by_a):
        print("\n  A=0x%x (%d 种):" % (a, len(by_a[a])))
        for k, n in by_a[a].most_common(6):
            print("    B1B2=%s x%d" % (k, n))

    # 完整数据流顺序（看是否为序列）
    print("\n" + "=" * 76)
    print("五、a3e066 数据的出现顺序（前 40）")
    print("=" * 76)
    for i, s in enumerate(samples[:40], 1):
        print("  %2d. %s  (A=%x)" % (i, s.hex(), s[0] >> 4), end="")
        if i % 4 == 0:
            print()


if __name__ == "__main__":
    main()
