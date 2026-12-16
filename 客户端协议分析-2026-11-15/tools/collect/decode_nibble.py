# -*- coding: utf-8 -*-
"""终极解码：每字节高4位是数据，低4位是类型标记(6/c/0)。

验证方法：
  1. 提取所有字节的 (高4位, 低4位)
  2. 统计低4位的值 → 确认是有限集合
  3. 用低4位分组，看高4位的数据规律
  4. 尝试用高4位拼出技能ID
"""
import struct
from collections import Counter, defaultdict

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

    # 1) 低 4 位分布
    print("=" * 76)
    print("一、低 4 位（类型标记）分布")
    print("=" * 76)
    low = Counter()
    high_by_low = defaultdict(Counter)
    for _d, f in fr:
        for b in f:
            lo = b & 0x0F
            hi = b >> 4
            low[lo] += 1
            high_by_low[lo][hi] += 1
    total = sum(low.values())
    for lo, n in low.most_common():
        print("  低4位 0x%x (%s) : %7d  %.2f%%"
              % (lo, format(lo, "04b"), n, 100.0 * n / total))

    # 2) 低4位=6 时的 高4位分布
    print("\n" + "=" * 76)
    print("二、低4位=6 时，高4位取值分布（这才是真实数据）")
    print("=" * 76)
    for lo in (6, 0xC, 0x0, 0xE):
        if lo not in high_by_low:
            continue
        hc = high_by_low[lo]
        tot = sum(hc.values())
        if tot < 100:
            continue
        print("\n  低4位=0x%x 共 %d 次:" % (lo, tot))
        for hi, n in hc.most_common(8):
            print("    高4位 0x%x : %6d  %.1f%%" % (hi, n, 100.0 * n / tot))

    # 3) 提取所有「数据 nibble」（低4位=6或c）
    print("\n" + "=" * 76)
    print("三、抽取数据 nibble 序列")
    print("=" * 76)
    for di, f in fr[:10]:
        nibs = []
        for b in f:
            lo = b & 0x0F
            hi = b >> 4
            if lo in (6, 0xC):
                nibs.append(hi)
        s = "".join("%x" % x for x in nibs)
        print("  %s len=%2d : %s"
              % ("UP" if di == 1 else "DN", len(f), s))

    # 4) 用高4位序列重新切帧（找长度/命令）
    print("\n" + "=" * 76)
    print("四、整条流的高4位序列")
    print("=" * 76)
    for di, f in fr[:4]:
        hi_all = "".join("%x" % (b >> 4) for b in f)
        print("  %s: %s" % ("UP" if di == 1 else "DN", hi_all))

    # 5) 检查是否有固定模式
    print("\n" + "=" * 76)
    print("五、两字节组合（高4位, 低4位）频率 TOP 20")
    print("=" * 76)
    pair = Counter()
    for _d, f in fr:
        for b in f:
            pair[(b >> 4, b & 0xF)] += 1
    for (hi, lo), n in pair.most_common(20):
        print("  高=%x 低=%x  -> 0x%x%x  x%d" % (hi, lo, hi, lo, n))

    # 6) 尝试：只看低4位=6的字节，用高4位拼 8bit
    print("\n" + "=" * 76)
    print("六、尝试：低4位=6 的高4位 两两拼成字节")
    print("=" * 76)
    for di, f in fr[:6]:
        nibs = [b >> 4 for b in f if (b & 0xF) == 6]
        bys = []
        for i in range(0, len(nibs) - 1, 2):
            bys.append("%02x" % ((nibs[i] << 4) | nibs[i + 1]))
        print("  %s: %s" % ("UP" if di == 1 else "DN", " ".join(bys)))
        asc = "".join(chr(int(x, 16)) if 32 <= int(x, 16) < 127 else "."
                      for x in bys)
        print("      asc: %s" % asc)


if __name__ == "__main__":
    main()
