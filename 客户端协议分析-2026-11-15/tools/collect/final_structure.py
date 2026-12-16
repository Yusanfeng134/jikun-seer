# -*- coding: utf-8 -*-
"""最终结构还原：首字节是序列号，不是命令类型。

18 字节帧结构：
  S0 cb X Y T | a3e066 | [A][B][C] | e0 | 9ebdb58c | [4][5]

  S0 = 序列号（0x22/0x3a/0x3b/0x3e/0x60/0x61...）
  cb = 固定 0xcb
  X Y = 数据
  T = 类型（0x07/0x08/0x1c/0x1f/0x13/0x04/0x19/0x03...）
  [A][B][C] = 技能数据
  [4][5] = 状态
"""
import struct
from collections import Counter, defaultdict

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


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


def main():
    fs = load()
    sel = [f for f in fs if len(f) == 18 and b"\xa3\xe0\x66" in f]
    sel = [f for f in sel if f[5:8] == b"\xa3\xe0\x66"]
    print("标准 18 字节帧（a3e066 在偏移5）: %d" % len(sel))

    print("\n" + "=" * 78)
    print("一、5 字节前缀逐位分析")
    print("=" * 78)
    for pos in range(5):
        vals = Counter(f[pos] for f in sel)
        print("  偏移%d: %d 种, 最常见 %s"
              % (pos, len(vals),
                 ", ".join("%02x(%d)" % (k, v) for k, v in vals.most_common(5))))

    print("\n" + "=" * 78)
    print("二、偏移1 是否恒为 0xcb")
    print("=" * 78)
    c1 = Counter(f[1] for f in sel)
    print("  %s" % dict(c1))

    print("\n" + "=" * 78)
    print("三、技能数据（偏移8-10）分布")
    print("=" * 78)
    skills = Counter(f[8:11].hex() for f in sel)
    for k, v in skills.most_common(15):
        print("  %s x%d" % (k, v))

    print("\n" + "=" * 78)
    print("四、技能数据 vs 前缀第5字节（偏移4=类型?）")
    print("=" * 78)
    pair = defaultdict(Counter)
    for f in sel:
        pair[f[8:11].hex()][f[4]] += 1
    for sk in sorted(pair, key=lambda x: -sum(pair[x].values()))[:10]:
        types = pair[sk]
        print("  技能 %s -> 类型 %s"
              % (sk, dict(types)))

    print("\n" + "=" * 78)
    print("五、尾部状态（偏移16-17）")
    print("=" * 78)
    tail = Counter(f[16:18].hex() for f in sel)
    for k, v in tail.most_common(10):
        print("  %s x%d" % (k, v))

    print("\n" + "=" * 78)
    print("六、完整帧列表（按类型排序）")
    print("=" * 78)
    by_type = defaultdict(list)
    for f in sel:
        by_type[f[4]].append(f)
    for t in sorted(by_type, key=lambda x: -len(by_type[x])):
        print("\n  类型 0x%02x (%d 帧):" % (t, len(by_type[t])))
        for f in by_type[t][:5]:
            print("    %s  技能=%s" % (f.hex(), f[8:11].hex()))

    # 序列号分析
    print("\n" + "=" * 78)
    print("七、首字节序列号：是否是递增/随机")
    print("=" * 78)
    seq = [f[0] for f in sel[:40]]
    print("  %s" % " ".join("%02x" % s for s in seq))


if __name__ == "__main__":
    main()
