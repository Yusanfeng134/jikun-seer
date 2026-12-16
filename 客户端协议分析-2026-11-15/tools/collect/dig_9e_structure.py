# -*- coding: utf-8 -*-
"""深挖 0xa3 -> 0xc6 的请求-响应配对。

结构假设：
  [长度4][0x9e 帧类型][bdb58c 会话ID][...][0xe0 结束]
  命令号在偏移 3（帧类型字节之后）
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load_recs():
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


def frames(recs):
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
    fr = frames(load_recs())
    print("总帧:", len(fr))

    # 1) 确认 0x9e 帧头结构
    print("\n" + "=" * 74)
    print("一、0x9e 开头的帧 —— 结构分析")
    print("=" * 74)
    n9e = [f for _d, f in fr if f and f[0] == 0x9e]
    print("  0x9e 帧: %d 个" % len(n9e))
    for f in n9e[:6]:
        print("    %s" % f.hex())

    # 检查偏移 1-3 是否恒定
    if n9e:
        for pos in range(min(len(f) for f in n9e)):
            vals = sorted(set(f[pos] for f in n9e))
            if len(vals) == 1:
                print("    偏移%2d: 恒定 0x%02x" % (pos, vals[0]))
            elif len(vals) <= 8:
                print("    偏移%2d: %s" % (pos, ["%02x" % v for v in vals]))
            else:
                print("    偏移%2d: 高熵 %d种" % (pos, len(vals)))

    # 2) 检查所有帧的结尾是否 e0
    print("\n" + "=" * 74)
    print("二、所有帧的结尾字节分布")
    print("=" * 74)
    ends = Counter(f[-1] for _d, f in fr if f)
    for b, n in ends.most_common(10):
        print("  结尾 0x%02x : %d 帧" % (b, n))

    # 3) 上下行偏移1-3 是否相同
    print("\n" + "=" * 74)
    print("三、上行 vs 下行的偏移1-3")
    print("=" * 74)
    up_magic = Counter()
    dn_magic = Counter()
    for d, f in fr:
        if len(f) >= 4:
            if d == 1:
                up_magic[f[1:4].hex()] += 1
            else:
                dn_magic[f[1:4].hex()] += 1
    print("  上行偏移1-3:")
    for m, n in up_magic.most_common(6):
        print("    %s x%d" % (m, n))
    print("  下行偏移1-3:")
    for m, n in dn_magic.most_common(6):
        print("    %s x%d" % (m, n))

    # 4) 0xa3 / 0xc6 配对详解
    print("\n" + "=" * 74)
    print("四、0xa3 -> 0xc6 配对详解")
    print("=" * 74)
    pairs = []
    for i in range(len(fr) - 1):
        d1, f1 = fr[i]
        d2, f2 = fr[i + 1]
        if d1 == 1 and d2 == 0 and f1 and f2 and f1[0] == 0xa3:
            pairs.append((f1, f2))
    print("  0xa3 后紧跟下行的次数: %d" % len(pairs))
    for i, (req, resp) in enumerate(pairs[:10], 1):
        print("\n  [%d] 请求 (len=%d): %s" % (i, len(req), req.hex()))
        print("      响应 (len=%d): %s" % (len(resp), resp.hex()))

    # 5) 所有 0xa3 帧
    print("\n" + "=" * 74)
    print("五、所有 0xa3 帧（%d 个）"
          % sum(1 for d, f in fr if d == 1 and f and f[0] == 0xa3))
    print("=" * 74)
    for d, f in fr:
        if d == 1 and f and f[0] == 0xa3:
            print("  len=%-3d %s" % (len(f), f.hex()))


if __name__ == "__main__":
    main()
