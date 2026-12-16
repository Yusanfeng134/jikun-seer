# -*- coding: utf-8 -*-
"""完整还原战斗回合结构。

帧序列模式：
  14 → 22 → 22 → 22 → 26   一回合
  14 → 18 → 18 → 14 → 26   另一回合

每个帧都含两个子包：
  子包A: a3e066 + 数据 + e0
  子包B: 9ebdb58c + 数据
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"
CH_A = b"\xa3\xe0\x66"
CH_B = b"\x9e\xbd\xb5\x8c"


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
    for seg in ups:
        i = 0
        while i + 4 <= len(seg):
            fl = struct.unpack(">I", seg[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(seg):
                fs.append(seg[i + 4:i + fl])
                i += fl
            else:
                break
    return fs


def parse_channels(f):
    """拆出两个子包。"""
    ia = f.find(CH_A)
    ib = f.find(CH_B)
    out = {"A": None, "B": None, "raw": f.hex(), "len": len(f)}

    if ia >= 0:
        # 子包A: a3e066 之后到 e0 之前
        rest = f[ia + 3:]
        e = rest.find(b"\xe0")
        if e < 0:
            e = len(rest)
        out["A"] = rest[:e].hex()
        out["A_after_e0"] = rest[e + 1:].hex() if e + 1 <= len(rest) else ""

    if ib >= 0:
        # 子包B: 9ebdb58c 之后的内容
        out["B"] = f[ib + 4:].hex()

    # 子包A 在子包B 之前？
    if ia >= 0 and ib >= 0:
        out["A_first"] = ia < ib
    return out


def main():
    fs = load()
    print("总帧: %d" % len(fs))

    # 分析每个长度类的通道内容
    print("\n" + "=" * 78)
    print("一、各长度的子包内容")
    print("=" * 78)
    by_len = {}
    for f in fs:
        by_len.setdefault(len(f), []).append(f)

    for ln in sorted(by_len, key=lambda x: -len(by_len[x]))[:6]:
        group = by_len[ln]
        print("\n  ═══ 长度 %d (%d 帧) ═══" % (ln, len(group)))
        parsed = [parse_channels(f) for f in group]

        # A 的取值
        aset = Counter(p["A"] for p in parsed if p["A"])
        print("    子包A(前5): %s"
              % ", ".join("%s x%d" % (k[:10], v)
                          for k, v in aset.most_common(3)))
        # B 的取值
        bset = Counter(p["B"] for p in parsed if p["B"])
        print("    子包B(前5): %s"
              % ", ".join("%s x%d" % (k[:10], v)
                          for k, v in bset.most_common(3)))

        # 顺序
        order = Counter(p.get("A_first") for p in parsed)
        print("    A 在 B 前面: %s" % dict(order))

        # 样例
        for f in group[:3]:
            p = parse_channels(f)
            print("    样例: %s" % f.hex())

    # 回合模式
    print("\n" + "=" * 78)
    print("二、回合模式（按长度序列切分）")
    print("=" * 78)
    lens = [len(f) for f in fs]
    # 找 26 帧作为回合边界
    rounds = []
    cur = []
    for i, ln in enumerate(lens):
        cur.append(ln)
        if ln == 26 and len(cur) > 1:
            rounds.append(cur)
            cur = []
    print("  识别出 %d 个回合单元" % len(rounds))
    for i, r in enumerate(rounds[:12], 1):
        print("    回合%2d: %s" % (i, " ".join(str(x) for x in r)))

    print("\n  回合长度统计:")
    rl = Counter(len(r) for r in rounds)
    for k, v in rl.most_common():
        print("    %d 帧: %d 个回合" % (k, v))

    # 找最标准的回合
    print("\n" + "=" * 78)
    print("三、最常见的回合模式")
    print("=" * 78)
    pat = Counter(tuple(r) for r in rounds)
    for p, n in pat.most_common(8):
        print("  %-40s x%d" % (p, n))


if __name__ == "__main__":
    main()
