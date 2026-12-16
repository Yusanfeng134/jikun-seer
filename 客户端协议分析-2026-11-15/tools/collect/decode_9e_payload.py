# -*- coding: utf-8 -*-
"""解出 0x9e 帧的数据载荷编码。

关键观察：
  - 偏移 0:    0x9e  帧类型
  - 偏移 1-3:  bdb58c 会话ID
  - 偏移 13+:  数据负载
  - payload 中 e0 是字段分隔符，不是帧尾

思路：把帧按 e0 切成段，看每段的规律。
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load_frames():
    d = open(CAP, "rb").read()
    pos = 0
    recs = []
    while pos + 3 <= len(d):
        direction = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        recs.append((direction, d[pos:pos + ln]))
        pos += ln
    out = []
    for direction, p in recs:
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append((direction, p[i + 4:i + fl]))
                i += fl
            else:
                break
    return out


def main():
    fr = load_frames()

    # 只看 0x9e 帧
    n9e = [(d, f) for d, f in fr if f and f[0] == 0x9e]
    print("0x9e 帧: %d 个" % len(n9e))

    print("\n" + "=" * 76)
    print("一、按 0xe0 切段")
    print("=" * 76)
    for d, f in n9e[:5]:
        parts = f.split(b"\xe0")
        print("\n  %s 帧 len=%d: %s"
              % ("UP" if d == 1 else "DN", len(f), f.hex()))
        for i, p in enumerate(parts):
            print("    段%d: %s" % (i, p.hex()))

    # 统计各段长度
    print("\n" + "=" * 76)
    print("二、段长度分布")
    print("=" * 76)
    seglens = Counter()
    for _d, f in n9e:
        for p in f.split(b"\xe0"):
            seglens[len(p)] += 1
    for ln, n in seglens.most_common(12):
        print("  长度 %-2d : %d 段" % (ln, n))

    # 检查首个段（应该含 9ebdb58c）
    print("\n" + "=" * 76)
    print("三、第一段的固定前缀")
    print("=" * 76)
    first = Counter()
    for _d, f in n9e:
        p = f.split(b"\xe0")[0]
        first[p[:4].hex()] += 1
    for k, n in first.most_common(8):
        print("  %s x%d" % (k, n))

    # 关键：上下行 0x9e 帧对比（同结构）
    print("\n" + "=" * 76)
    print("四、上行 vs 下行 0x9e 帧逐一对比")
    print("=" * 76)
    ups = [f for d, f in n9e if d == 1]
    dns = [f for d, f in n9e if d == 0]
    print("  上行 %d 个 / 下行 %d 个" % (len(ups), len(dns)))
    print("\n  上行样例:")
    for f in ups[:8]:
        print("    %s" % f.hex())
    print("  下行样例:")
    for f in dns[:8]:
        print("    %s" % f.hex())

    # 找上下行相同的帧
    print("\n" + "=" * 76)
    print("五、完全相同的帧（上下行都有）")
    print("=" * 76)
    up_set = Counter(ups)
    dn_set = Counter(dns)
    same = set(up_set) & set(dn_set)
    if same:
        for f in list(same)[:10]:
            print("  %s  (上行%d次 下行%d次)"
                  % (f.hex(), up_set[f], dn_set[f]))
    else:
        print("  无完全相同帧")

    # 分析偏移 4-5 的编码
    print("\n" + "=" * 76)
    print("六、偏移 4-5 的取值组合（可能是操作类型）")
    print("=" * 76)
    combos = Counter()
    for d, f in n9e:
        if len(f) >= 6:
            combos[(("UP" if d == 1 else "DN"), f[4], f[5])] += 1
    for (tag, a, b), n in combos.most_common(15):
        print("  %s  偏移4=0x%02x 偏移5=0x%02x  x%d" % (tag, a, b, n))


if __name__ == "__main__":
    main()
