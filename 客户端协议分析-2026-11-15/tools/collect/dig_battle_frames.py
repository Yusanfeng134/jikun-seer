# -*- coding: utf-8 -*-
"""深挖战斗帧：0x2c/0x4c/0x6c 的结构与内容。"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_auto\cap_091845.bin"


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
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if fl < 4 or fl > 8000 or i + fl > len(stream):
            i += 1
            continue
        out.append(stream[i + 4:i + fl])
        i += fl
    return out


def main():
    fs = frames()
    print("总帧数:", len(fs))

    for target in (0x2c, 0x4c, 0x6c, 0xc6, 0xe6):
        sel = [f for f in fs if f and f[0] == target]
        if not sel:
            continue
        print("\n" + "=" * 74)
        print("命令 0x%02x  (%d 帧, 长度 %d)"
              % (target, len(sel), len(sel[0])))
        print("=" * 74)
        for i, f in enumerate(sel[:10], 1):
            print("  [%d] %s" % (i, f.hex()))

        # 逐字节分析
        if len(sel) >= 3:
            print("\n  逐字节变化:")
            for pos in range(len(sel[0])):
                vals = [f[pos] for f in sel]
                uniq = sorted(set(vals))
                if len(uniq) == 1:
                    print("    位置%2d: 恒定 0x%02x" % (pos, uniq[0]))
                elif len(uniq) <= 6:
                    print("    位置%2d: %s" % (pos, ["%02x" % v for v in uniq]))
                else:
                    print("    位置%2d: 高熵 (%d 种) 样例 %s"
                          % (pos, len(uniq), ["%02x" % v for v in uniq[:5]]))

    # 观察时间顺序：0x2c/0x4c/0x6c 是否交替出现
    print("\n" + "=" * 74)
    print("出招序列（按时间顺序，只看 0x2c/0x4c/0x6c/0xc6/0xe6）")
    print("=" * 74)
    seq = [f[0] for f in fs if f and f[0] in (0x2c, 0x4c, 0x6c, 0xc6, 0xe6)]
    print("  " + " ".join("%02x" % c for c in seq[:60]))


if __name__ == "__main__":
    main()
