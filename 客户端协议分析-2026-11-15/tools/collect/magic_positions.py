# -*- coding: utf-8 -*-
"""分析魔数在帧内的位置与上下文。

各局魔数：
  第1/2局: 8a543c7fac（5字节）  + 83602c（3字节）
  第3/4局: 032a2c（3字节）      + e0ffdd7f26（5字节）
  第5局:   9ebdb58c（4字节）
"""
import struct
import os
from collections import Counter

CAPS = [
    (r"C:\pktcap\flash_auto\cap_091845.bin", "第1局", "raw",
     [b"\x8a\x54\x3c\x7f\xac", b"\x83\x60\x2c"]),
    (r"C:\pktcap\flash_exp1\exp1_092614.bin", "第3局", "raw",
     [b"\x03\x2a\x2c", b"\xe0\xff\xdd\x7f\x26"]),
    (r"C:\pktcap\flash_bi\final_093458.bin", "第5局", "bidi",
     [b"\x9e\xbd\xb5\x8c"]),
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
    for path, label, kind, magics in CAPS:
        if not os.path.exists(path):
            continue
        fs = frames(load(path, kind))
        print("\n" + "=" * 78)
        print("%s : %d 帧" % (label, len(fs)))
        print("=" * 78)

        for magic in magics:
            mh = magic.hex()
            print("\n  【魔数 %s】" % mh)
            positions = Counter()
            found = 0
            for f in fs:
                idx = f.find(magic)
                if idx >= 0:
                    found += 1
                    positions[idx] += 1
            print("    出现帧数: %d / %d" % (found, len(fs)))
            print("    位置分布: %s"
                  % ", ".join("偏移%d x%d" % (k, v)
                              for k, v in positions.most_common(6)))

            # 看魔数前后的内容
            print("    上下文样例:")
            shown = 0
            for f in fs:
                idx = f.find(magic)
                if idx < 0 or shown >= 5:
                    continue
                s = max(0, idx - 8)
                e = min(len(f), idx + len(magic) + 12)
                before = f[s:idx].hex()
                after = f[idx + len(magic):e].hex()
                print("      ...%-20s [%s] %s..."
                      % (before, mh, after))
                shown += 1

        # 帧长度分布
        c = Counter(len(f) for f in fs)
        print("\n  帧长度: %s"
              % " ".join("L%d:%d" % (k, v) for k, v in
                         sorted(c.items(), key=lambda x: -x[1])[:8]))


if __name__ == "__main__":
    main()
