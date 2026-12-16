# -*- coding: utf-8 -*-
"""用已知技能 ID 反推 Flash 帧的位域编码。

已知技能 ID：
  28435, 28436, 36842, 36846    (万里春·北鸟)
  16961, 23836, 16959           (不动明王)
  38393 万苍书帝录, 29351 艳罗剑典 (帝录天锋)

策略：
  技能 ID 的常见编码方式：
  1. 直接 32 位（大端/小端）
  2. 位域分离：high4/low4 存不同字节
  3. 变长编码（varint）
  4. 加固定偏移
"""
import struct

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


def main():
    fs = frames()
    print("帧数:", len(fs))

    # 1) 直接搜索技能 ID 的各种编码
    print("\n" + "=" * 74)
    print("一、直接搜索技能 ID 的编码")
    print("=" * 74)
    allb = b"".join(fs)
    for sid in KNOWN_SKILLS:
        hits = []
        pats = []
        for fmt, name in ((">I", "BE32"), ("<I", "LE32"),
                          (">H", "BE16"), ("<H", "LE16")):
            try:
                p = struct.pack(fmt, sid)
            except struct.error:
                continue
            n = allb.count(p)
            if n:
                hits.append("%s x%d" % (name, n))
        print("  %-6d %s" % (sid, ", ".join(hits) if hits else "(未找到)"))

    # 2) 位域分离假设：技能 ID 拆成 4 个 nibble，看是否分散存放
    print("\n" + "=" * 74)
    print("二、分析 0x2c 帧的变化字节（位域）")
    print("=" * 74)
    sel = [f for f in fs if f and f[0] == 0x2c]
    print("0x2c 帧共 %d 个，长度分布: %s"
          % (len(sel), sorted(set(len(f) for f in sel))))
    for f in sel[:12]:
        print("  len=%-2d %s" % (len(f), f.hex()))

    # 3) 找出所有帧里的「会变化的结构化片段」
    print("\n" + "=" * 74)
    print("三、0xc6 帧分析（15 次，可能是心跳/状态）")
    print("=" * 74)
    c6 = [f for f in fs if f and f[0] == 0xc6]
    for f in c6[:10]:
        print("  len=%-2d %s" % (len(f), f.hex()))
    if len(c6) >= 2:
        print("\n  变化位置:")
        for pos in range(min(len(f) for f in c6)):
            vals = sorted(set(f[pos] for f in c6))
            if len(vals) > 1:
                print("    位置%2d: %s"
                      % (pos, ["%02x" % v for v in vals[:8]]))

    # 4) 0xe6 帧（8次，换人？）
    print("\n" + "=" * 74)
    print("四、0xe6 帧（8 次）")
    print("=" * 74)
    e6 = [f for f in fs if f and f[0] == 0xe6]
    for f in e6[:8]:
        print("  len=%-2d %s" % (len(f), f.hex()))


if __name__ == "__main__":
    main()
