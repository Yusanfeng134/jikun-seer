# -*- coding: utf-8 -*-
"""位域解码：pos9/pos10 组成 12 位数据。

结构：
  pos9  = [A:4位数据][0110:4位固定]
  pos10 = [B:4位][C:4位]
  数据 = A<<8 | B<<4 | C   (12 位)

对比：已知技能 ID 的低 12 位
"""
import struct

CAP = r"C:\pktcap\flash_auto\cap_091845.bin"
KNOWN_SKILLS = [28435, 28436, 36842, 36846, 16961, 23836, 16959,
                38393, 29351, 38008, 38009, 38010, 37512, 37513,
                32929, 38391, 38392, 38423, 25679, 28973, 37809,
                25898, 25899, 31577, 31581, 31582]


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

    print("=" * 78)
    print("位域解码：pos9 高4位 + pos10 全8位 = 12 位数据")
    print("=" * 78)
    print("  帧  pos9  pos10   A  B  C   12位值   低12位匹配?")
    for i, f in enumerate(c6c, 1):
        if len(f) < 11:
            continue
        p9, p10 = f[9], f[10]
        A = p9 >> 4
        low4 = p9 & 0xF
        B = p10 >> 4
        C = p10 & 0xF
        val = (A << 8) | (B << 4) | C
        match = [k for k in KNOWN_SKILLS if (k & 0xFFF) == val]
        print("  %2d  %02x   %02x    %x %x %x   %4d (0x%03x)  %s"
              % (i, p9, p10, A, B, C, val, val,
                 ("MATCH %s" % match) if match else ""))

    # 尝试 16 位：pos8低4 + pos9高4 + pos10
    print("\n" + "=" * 78)
    print("尝试 16 位：pos10(8位) + pos9高4 + pos8低4")
    print("=" * 78)
    for i, f in enumerate(c6c, 1):
        if len(f) < 11:
            continue
        p8, p9, p10 = f[8], f[9], f[10]
        candidates = {
            "p10<<8|p9hi<<4|p8lo": (p10 << 8) | ((p9 >> 4) << 4) | (p8 & 0xF),
            "p9hi<<12|p10<<4|p8lo": ((p9 >> 4) << 12) | (p10 << 4) | (p8 & 0xF),
            "p8lo<<12|p9hi<<8|p10": ((p8 & 0xF) << 12) | ((p9 >> 4) << 8) | p10,
        }
        for name, v in candidates.items():
            if v in KNOWN_SKILLS:
                print("  帧%2d  %s = %d  *** 匹配 ***" % (i, name, v))

    # 展示所有 6c 帧的 pos8-10
    print("\n" + "=" * 78)
    print("所有 0x6c 帧的 pos8-10")
    print("=" * 78)
    for i, f in enumerate(c6c, 1):
        print("  帧%2d  %s" % (i, f[8:11].hex()))


if __name__ == "__main__":
    main()
