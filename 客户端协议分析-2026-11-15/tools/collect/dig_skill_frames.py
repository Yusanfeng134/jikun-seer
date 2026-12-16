# -*- coding: utf-8 -*-
"""提取 0x2c 出招帧的变化字节，尝试还原出招参数（技能ID）。"""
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
    sel = [f for f in fs if f and f[0] == 0x2c]
    print("0x2c 帧: %d 个" % len(sel))

    # 只取长度 22 的（最规整的出招帧）
    sel22 = [f for f in sel if len(f) == 22]
    sel34 = [f for f in sel if len(f) == 34]
    print("  长度22: %d   长度34: %d" % (len(sel22), len(sel34)))

    print("\n" + "=" * 74)
    print("长度22 的 0x2c 帧（出招帧）逐帧对比")
    print("=" * 74)
    for i, f in enumerate(sel22, 1):
        print("  [%2d] %s" % (i, f.hex()))

    if len(sel22) >= 2:
        print("\n" + "=" * 74)
        print("对比：找出变化位置")
        print("=" * 74)
        base = sel22[0]
        for pos in range(len(base)):
            vals = sorted(set(f[pos] for f in sel22))
            if len(vals) > 1:
                print("  位置%2d: %s" % (pos, ["%02x" % v for v in vals]))

    print("\n" + "=" * 74)
    print("长度34 的 0x2c 帧")
    print("=" * 74)
    for i, f in enumerate(sel34, 1):
        print("  [%2d] %s" % (i, f.hex()))

    if len(sel34) >= 2:
        print("\n  变化位置:")
        for pos in range(min(len(f) for f in sel34)):
            vals = sorted(set(f[pos] for f in sel34))
            if len(vals) > 1 and len(vals) <= 8:
                print("    位置%2d: %s" % (pos, ["%02x" % v for v in vals]))

    # 时间顺序
    print("\n" + "=" * 74)
    print("帧序列（前 40）")
    print("=" * 74)
    for i, f in enumerate(fs[:40], 1):
        print("  %2d. len=%-2d cmd=0x%02x" % (i, len(f), f[0]))


if __name__ == "__main__":
    main()
