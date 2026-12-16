# -*- coding: utf-8 -*-
"""重新解析：识别固定头标记，剥离后看真正的数据。

观察到的帧头：
  032a2c      (3字节)
  ffdd7f26    (4字节)
  07xxxx      (变化)
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_exp1\exp1_092614.bin"


def frames():
    d = open(CAP, "rb").read()
    pos = 0
    stream = b""
    while pos + 2 <= len(d):
        ln = struct.unpack(">H", d[pos:pos + 2])[0]
        pos += 2
        if ln <= 0 or pos + ln > len(d):
            break
        pkt = d[pos:pos + ln]
        pos += ln
        if len(pkt) < 20:
            continue
        ihl = (pkt[0] & 0x0F) * 4
        if pkt[9] != 6 or len(pkt) < ihl + 20:
            continue
        tcp = pkt[ihl:]
        doff = (tcp[12] >> 4) * 4
        stream += tcp[doff:]

    out = []
    i = 0
    bad = 0
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if fl < 4 or fl > 800 or i + fl > len(stream):
            i += 1
            bad += 1
            continue
        out.append(stream[i + 4:i + fl])
        i += fl
    return out, bad


def main():
    fs, bad = frames()
    print("帧数: %d   坏帧字节: %d" % (len(fs), bad))

    # 统计前 4 字节的组合
    print("\n" + "=" * 74)
    print("帧头（body 前 4 字节）分布")
    print("=" * 74)
    heads = Counter(f[:4] for f in fs if len(f) >= 4)
    for h, n in heads.most_common(20):
        print("  %s x%d" % (h.hex(), n))

    # 分类：以 032a2c 开头 / ffdd7f26 开头 / 其他
    print("\n" + "=" * 74)
    print("按帧头分类")
    print("=" * 74)
    cats = {"032a2c": [], "ffdd7f26": [], "other": []}
    for f in fs:
        if f.startswith(b"\x03\x2a\x2c"):
            cats["032a2c"].append(f)
        elif f.startswith(b"\xff\xdd\x7f\x26"):
            cats["ffdd7f26"].append(f)
        else:
            cats["other"].append(f)
    for k, v in cats.items():
        print("  %-10s %d 帧  长度分布=%s"
              % (k, len(v), sorted(set(len(x) for x in v))))

    # 032a2c 类：剥离 3 字节头后看内容
    print("\n" + "=" * 74)
    print("【032a2c 类】剥离 3 字节头")
    print("=" * 74)
    for f in cats["032a2c"][:15]:
        body = f[3:]
        print("  full=%-34s  body=%s" % (f.hex(), body.hex()))

    print("\n  body 变化位置:")
    grp = cats["032a2c"]
    if grp:
        minl = min(len(x) - 3 for x in grp)
        for pos in range(minl):
            vals = sorted(set(x[3 + pos] for x in grp))
            if len(vals) == 1:
                print("    位置%2d: 恒定 0x%02x" % (pos, vals[0]))
            elif len(vals) <= 8:
                print("    位置%2d: %s" % (pos, ["%02x" % v for v in vals]))
            else:
                print("    位置%2d: 高熵 %d种" % (pos, len(vals)))

    # ffdd7f26 类
    print("\n" + "=" * 74)
    print("【ffdd7f26 类】剥离 4 字节头")
    print("=" * 74)
    for f in cats["ffdd7f26"][:10]:
        print("  full=%-46s  body=%s"
              % (f.hex(), f[4:].hex()))

    print("\n  body 变化位置:")
    grp2 = cats["ffdd7f26"]
    if grp2:
        minl = min(len(x) - 4 for x in grp2)
        for pos in range(minl):
            vals = sorted(set(x[4 + pos] for x in grp2))
            if len(vals) == 1:
                print("    位置%2d: 恒定 0x%02x" % (pos, vals[0]))
            elif len(vals) <= 8:
                print("    位置%2d: %s" % (pos, ["%02x" % v for v in vals]))
            else:
                print("    位置%2d: 高熵 %d种" % (pos, len(vals)))

    # 其他类
    print("\n" + "=" * 74)
    print("【其他类】")
    print("=" * 74)
    for f in cats["other"][:12]:
        print("  len=%-3d %s" % (len(f), f.hex()))


if __name__ == "__main__":
    main()
