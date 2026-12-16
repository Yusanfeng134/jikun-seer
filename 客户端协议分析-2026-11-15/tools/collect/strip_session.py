# -*- coding: utf-8 -*-
"""剥离会话标识后，对比各局的真实数据。

发现：
  前 3 字节是会话/连接标识（每局固定）
  真正的数据在偏移 4 之后
  帧类型可能也在偏移 4
"""
import struct
import os
from collections import Counter, defaultdict

CAPS = [
    (r"C:\pktcap\flash_auto\cap_091845.bin", "第1局", "raw"),
    (r"C:\pktcap\flash_auto\cap_091526.bin", "第2局", "raw"),
    (r"C:\pktcap\flash_exp1\exp1_092614.bin", "第3局", "raw"),
    (r"C:\pktcap\flash_exp1\exp1_092525.bin", "第4局", "raw"),
    (r"C:\pktcap\flash_bi\final_093458.bin", "第5局", "bidi"),
]


def load(path, kind):
    d = open(path, "rb").read()
    pos = 0
    segs = []
    if kind == "raw":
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
            if len(tcp) > doff:
                segs.append(tcp[doff:])
    else:
        while pos + 3 <= len(d):
            di = d[pos]
            ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
            pos += 3
            if ln <= 0 or pos + ln > len(d):
                break
            if di == 1:
                segs.append(d[pos:pos + ln])
            pos += ln
    return segs


def frames(segs):
    out = []
    for p in segs:
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append(p[i + 4:i + fl])
                i += fl
            else:
                break
    return out


def main():
    data = {}
    for path, label, kind in CAPS:
        if not os.path.exists(path):
            continue
        fs = frames(load(path, kind))
        data[label] = fs

    # 前置标识统计
    print("=" * 76)
    print("一、每局的前置标识（前 3 字节）")
    print("=" * 76)
    for label, fs in data.items():
        c = Counter(f[:3].hex() for f in fs if len(f) >= 3)
        top = c.most_common(3)
        print("  %-12s %s" % (label,
                               ", ".join("%s x%d" % (k, v) for k, v in top)))

    # 剥离前置标识后，看偏移 3 起的分
    print("\n" + "=" * 76)
    print("二、剥离前 3 字节后，帧首字节（可能是真正的类型）")
    print("=" * 76)
    for label, fs in data.items():
        c = Counter(f[3] for f in fs if len(f) > 3)
        top = c.most_common(8)
        print("  %-12s %s" % (label,
                               "  ".join("%02x:%d" % (k, v) for k, v in top)))

    # 14 字节帧的完整对比
    print("\n" + "=" * 76)
    print("三、14 字节帧：偏移 4 之后的位域")
    print("=" * 76)
    for label, fs in data.items():
        sel = [f for f in fs if len(f) == 14]
        if not sel:
            continue
        print("\n  【%s】%d 个" % (label, len(sel)))
        for pos in range(3, 14):
            tags = Counter(f[pos] & 0xF for f in sel)
            vals = Counter(f[pos] >> 4 for f in sel)
            print("    偏移%2d: 低4位=%s  高4位=%s"
                  % (pos,
                     "/".join("%x" % k for k, _ in tags.most_common(3)),
                     "/".join("%x" % k for k, _ in vals.most_common(4))))

    # 找跨局都出现位域的「数据槽」
    print("\n" + "=" * 76)
    print("四、跨局比较：14 字节帧偏移 4-13 的高4位取值集合")
    print("=" * 76)
    for pos in range(4, 14):
        print("\n  偏移 %d:" % pos)
        for label, fs in data.items():
            sel = [f for f in fs if len(f) == 14]
            if not sel:
                continue
            vals = sorted(set(f[pos] >> 4 for f in sel))
            print("    %-12s 高4位: %s"
                  % (label, " ".join("%x" % v for v in vals)))

    # 关键：找「低4位恒定、高4位变化」的槽
    print("\n" + "=" * 76)
    print("五、判定：哪些偏移是数据槽（低4位恒定 + 高4位变化）")
    print("=" * 76)
    for label, fs in data.items():
        sel = [f for f in fs if len(f) == 14]
        if len(sel) < 5:
            continue
        print("\n  【%s】" % label)
        for pos in range(3, 14):
            tags = set(f[pos] & 0xF for f in sel)
            vals = set(f[pos] >> 4 for f in sel)
            if len(tags) <= 2 and len(vals) >= 3:
                print("    偏移%2d: ★数据槽  低4位=%s  高4位=%d种 %s"
                      % (pos, sorted("%x" % t for t in tags),
                         len(vals), sorted("%x" % v for v in vals)[:8]))


if __name__ == "__main__":
    main()
