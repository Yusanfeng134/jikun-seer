# -*- coding: utf-8 -*-
"""系统性解码 0x2c 帧的位域编码。

观察：pos9 低4位恒为 6，说明这是位域(data1=data>>N, data2=data次nibble)
AS3 ByteArray 的 writeByte 常见模式：
  writeByte(v >> 8); writeByte(v & 0xFF)   或
  writeByte(v); writeByte(v>>8)
但这里是 4-bit 分片，可能是：
  writeByte(hi4 | constant_low); writeByte(lo4 | ...)
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_auto\cap_091845.bin"
KNOWN_SKILLS = [28435, 28436, 36842, 36846, 16961, 23836, 16959,
                38393, 29351, 38008, 38009, 38010, 37512, 37513]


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


def nibbles(b):
    """把一个字节拆成高低 nibble。"""
    return (b >> 4) & 0x0F, b & 0x0F


def main():
    fs = frames()
    sel = [f for f in fs if f and f[0] == 0x2c and len(f) == 18]
    print("0x2c 18字节帧: %d 个" % len(sel))

    print("\n" + "=" * 78)
    print("逐 nibble 对比（位置 8-12，最可能有数据）")
    print("=" * 78)
    print("  帧  pos8  pos9  pos10 pos11 pos12   (nibble: hi/lo)")
    for i, f in enumerate(sel, 1):
        parts = []
        for pos in range(8, min(13, len(f))):
            hi, lo = nibbles(f[pos])
            parts.append("%x%x" % (hi, lo))
        print("  %2d  %s   hex=%s" % (i, "  ".join(parts),
                                      f[8:13].hex()))

    # 收集所有 nibble 序列
    print("\n" + "=" * 78)
    print("nibble 序列（位置 8-12 共 10 个 nibble）")
    print("=" * 78)
    seqs = []
    for f in sel:
        nibs = []
        for pos in range(8, min(13, len(f))):
            hi, lo = nibbles(f[pos])
            nibs.append(hi)
            nibs.append(lo)
        seqs.append(nibs)
        print("  %s" % "".join("%x" % x for x in nibs))

    # 尝试解读：如果技能 ID 是 2 字节，可能被拆成 hi4/low4
    print("\n" + "=" * 78)
    print("尝试组合：把 nibble 按不同方式拼成数值，与已知技能比对")
    print("=" * 78)

    results = Counter()
    for f in sel:
        # 常见布局：pos9 低4 + pos10 高4 ... 等
        for start in range(8, 12):
            for count in (3, 4):
                if start + count > len(f):
                    continue
                # 尝试：取 count 个字节，各取 nibble 拼接
                for combo in range(4):
                    vals = []
                    for k in range(count):
                        b = f[start + k]
                        vals.append(b >> 4 if (combo >> k) & 1 == 0 else b & 0x0F)
                    v = 0
                    for x in vals:
                        v = (v << 4) | x
                    if v in KNOWN_SKILLS:
                        results[("nib%d@%d" % (count, start), v)] += 1
            # 完整字节拼接
            for count in (2, 3):
                if start + count > len(f):
                    continue
                be = int.from_bytes(f[start:start + count], "big")
                le = int.from_bytes(f[start:start + count], "little")
                for v in (be, le):
                    if v in KNOWN_SKILLS:
                        results[("byte%d@%d" % (count, start), v)] += 1

    if results:
        print("找到匹配（很大可能是技能ID）：")
        for k, n in results.most_common(20):
            print("  %s  -> %d  x%d" % (k[0], k[1], n))
    else:
        print("未直接匹配，需要更多样本")

    # 显示所有帧的 pos9/pos10 组合
    print("\n" + "=" * 78)
    print("pos9/pos10 的 nibble 组合")
    print("=" * 78)
    c = Counter()
    for f in sel:
        if len(f) > 10:
            c[(f[9] >> 4, f[9] & 0xF, f[10] >> 4, f[10] & 0xF)] += 1
    for k, n in c.most_common():
        print("  hi/lo(pos9)=%x/%x  hi/lo(pos10)=%x/%x   x%d"
              % (k[0], k[1], k[2], k[3], n))


if __name__ == "__main__":
    main()
