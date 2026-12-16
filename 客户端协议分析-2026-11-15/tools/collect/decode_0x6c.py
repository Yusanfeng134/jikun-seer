# -*- coding: utf-8 -*-
"""解析 0x6c 帧（真正的出招请求）的编码。"""
import struct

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
    c6c = [f for f in fs if f and f[0] == 0x6c]
    print("0x6c 帧: %d 个" % len(c6c))

    print("\n" + "=" * 78)
    print("0x6c 帧完整对比")
    print("=" * 78)
    print("  帧  完整hex")
    for i, f in enumerate(c6c, 1):
        print("  %2d  %s" % (i, f.hex()))

    print("\n" + "=" * 78)
    print("逐字节变化分析")
    print("=" * 78)
    for pos in range(min(len(f) for f in c6c)):
        vals = sorted(set(f[pos] for f in c6c))
        if len(vals) == 1:
            print("  位置%2d: 恒定 0x%02x" % (pos, vals[0]))
        elif len(vals) <= 8:
            print("  位置%2d: %s   (低4位=%s 高4位=%s)"
                  % (pos, ["%02x" % v for v in vals],
                     sorted(set("%x" % (v & 0xF) for v in vals)),
                     sorted(set("%x" % (v >> 4) for v in vals))))
        else:
            print("  位置%2d: 高熵 %d 种" % (pos, len(vals)))

    # 提取候选数据
    print("\n" + "=" * 78)
    print("提取可变字段组合")
    print("=" * 78)
    for i, f in enumerate(c6c, 1):
        if len(f) < 12:
            continue
        p8, p9, p10, p11 = f[8], f[9], f[10], f[11]
        print("  %2d  pos8=%02x pos9=%02x pos10=%02x pos11=%02x"
              "   -> nibbles: %x%x %x%x %x%x %x%x"
              % (i, p8, p9, p10, p11,
                 p8 >> 4, p8 & 0xF, p9 >> 4, p9 & 0xF,
                 p10 >> 4, p10 & 0xF, p11 >> 4, p11 & 0xF))

    # 尝试：pos9低4 = 固定6, pos10低4 = 数据
    print("\n" + "=" * 78)
    print("假设：pos9 低4位固定=6，pos10 是数据")
    print("=" * 78)
    for i, f in enumerate(c6c, 1):
        if len(f) < 11:
            continue
        lo9 = f[9] & 0xF
        hi9 = f[9] >> 4
        hi10 = f[10] >> 4
        lo10 = f[10] & 0xF
        print("  %2d  低9=%x(应=6)  高9=%x  高10=%x  低10=%x"
              % (i, lo9, hi9, hi10, lo10))


if __name__ == "__main__":
    main()
