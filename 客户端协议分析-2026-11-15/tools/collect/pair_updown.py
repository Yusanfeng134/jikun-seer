# -*- coding: utf-8 -*-
"""上下行时间序列配对：找出请求-响应关系。"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load_seq():
    """按原始顺序读取，保留方向。"""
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
    return recs


def frames_from_recs(recs):
    """每个段内切帧，保留 (方向, 帧, 段序号)。"""
    out = []
    for idx, (direction, p) in enumerate(recs):
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append((direction, p[i + 4:i + fl], idx))
                i += fl
            else:
                break
    return out


def main():
    recs = load_seq()
    fr = frames_from_recs(recs)
    print("总帧: %d (上行 %d, 下行 %d)"
          % (len(fr), sum(1 for d, _, _ in fr if d == 1),
             sum(1 for d, _, _ in fr if d == 0)))

    # 时间序列：前 80 帧的方向+命令号
    print("\n" + "=" * 74)
    print("时间序列（前 80 帧）")
    print("=" * 74)
    seq = []
    for i, (direction, f, _seg) in enumerate(fr[:80]):
        tag = "UP" if direction == 1 else "DN"
        cmd = f[0] if f else 0
        seq.append("%s|%02x" % (tag, cmd))
    for k in range(0, len(seq), 10):
        print("  " + "  ".join(seq[k:k + 10]))

    # 命令号双向统计
    print("\n" + "=" * 74)
    print("命令号双向统计")
    print("=" * 74)
    up_c = Counter()
    dn_c = Counter()
    for direction, f, _ in fr:
        if not f:
            continue
        if direction == 1:
            up_c[f[0]] += 1
        else:
            dn_c[f[0]] += 1
    allc = set(up_c) | set(dn_c)
    print("  cmd    上行  下行")
    for c in sorted(allc, key=lambda x: -(up_c.get(x, 0) + dn_c.get(x, 0)))[:25]:
        print("  0x%02x   %4d  %4d" % (c, up_c.get(c, 0), dn_c.get(c, 0)))

    # 找出「上行后紧跟下行同一命令号」的模式
    print("\n" + "=" * 74)
    print("请求-响应配对（上行 cmd X 后，下行是否出现同 cmd）")
    print("=" * 74)
    pairs = Counter()
    for i in range(len(fr) - 1):
        d1, f1, _ = fr[i]
        d2, f2, _ = fr[i + 1]
        if d1 == 1 and d2 == 0 and f1 and f2:
            pairs[(f1[0], f2[0])] += 1
    for (a, b), n in pairs.most_common(20):
        mark = " <== 同命令" if a == b else ""
        print("  UP 0x%02x -> DN 0x%02x   x%d%s" % (a, b, n, mark))

    # 0x9e 心跳帧内容
    print("\n" + "=" * 74)
    print("0x9e 帧内容（心跳）")
    print("=" * 74)
    beats_up = [f for d, f, _ in fr if d == 1 and f and f[0] == 0x9e]
    beats_dn = [f for d, f, _ in fr if d == 0 and f and f[0] == 0x9e]
    print("  上行 0x9e: %d 个" % len(beats_up))
    for f in beats_up[:6]:
        print("    %s" % f.hex())
    print("  下行 0x9e: %d 个" % len(beats_dn))
    for f in beats_dn[:6]:
        print("    %s" % f.hex())


if __name__ == "__main__":
    main()
