# -*- coding: utf-8 -*-
"""深挖 14 字节帧的数据段编码。

观察到的结构（14 字节帧）：
  byte0     : 命令号（00,02,05,0b,0d,0f,10,11,12,13,17,18,19,1a,1b,1c,1f）
  byte1-3   : 83602c 恒定
  byte4-6   : 可变（疑似数值）
  byte7-10  : 8a543c7f 恒定
  byte11-13 : 尾部，有规律（e6/66/c6/a6/86/06/46，即低4位固定6）
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_raw2\cap_090758.bin"
UID = 919067599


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
        ln = struct.unpack(">I", stream[i:i + 4])[0]
        if ln < 4 or ln > 5000 or i + ln > len(stream):
            i += 1
            continue
        out.append(stream[i + 4:i + ln])
        i += ln
    return out


def main():
    fs = [f for f in frames() if len(f) == 14]
    print("14 字节帧: %d 个" % len(fs))

    print("\n" + "=" * 74)
    print("逐字节位分析")
    print("=" * 74)
    for pos in range(14):
        vals = [f[pos] for f in fs]
        print("  位置%2d: %s" % (pos, " ".join("%02x" % v for v in vals[:12])))

    print("\n" + "=" * 74)
    print("观察：末尾字节的低 4 位")
    print("=" * 74)
    for pos in (11, 12, 13):
        lows = set(f[pos] & 0x0F for f in fs)
        highs = set(f[pos] >> 4 for f in fs)
        print("  位置%d: 低4位=%s  高4位=%s"
              % (pos, sorted("%x" % v for v in lows),
                 sorted("%x" % v for v in highs)))

    print("\n" + "=" * 74)
    print("假设：数据段 byte4-6 是 32 位数值，试各种解码")
    print("=" * 74)
    for f in fs[:8]:
        seg = f[4:7]
        print("\n  帧 cmd=0x%02x  数据段=%s" % (f[0], seg.hex()))
        # 尝试不同组合
        combos = {
            "3字节BE": struct.unpack(">I", b"\x00" + seg)[0],
            "3字节LE": struct.unpack("<I", seg + b"\x00")[0],
        }
        for k, v in combos.items():
            print("     %s = %d (0x%x)" % (k, v, v))

    print("\n" + "=" * 74)
    print("查找 uid 相关：uid=0x36C7DBCF，低字节 0xCF")
    print("=" * 74)
    print("  观察位置0（命令号）值: %s"
          % sorted(set("%02x" % f[0] for f in frames())))

    # 命令号统计
    print("\n" + "=" * 74)
    print("所有帧长度 + 首字节（命令号）")
    print("=" * 74)
    allfs = frames()
    c = Counter((len(f), f[0]) for f in allfs)
    for (ln, cmd), n in sorted(c.items()):
        print("  len=%-3d cmd=0x%02x  x%d" % (ln, cmd, n))


if __name__ == "__main__":
    main()
