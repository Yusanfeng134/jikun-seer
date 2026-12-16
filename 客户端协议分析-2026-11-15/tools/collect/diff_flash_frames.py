# -*- coding: utf-8 -*-
"""用帧的相似性反推加密方式。

思路：
  1. 找出「除固定片段外完全相同」的帧 → 说明它们只差少数可变字段
  2. 用帧间异或找出加密模式
  3. 用已知明文（心跳帧通常全 0）反推密钥
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_raw2\cap_090758.bin"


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
    fs = frames()
    print("帧数:", len(fs))

    # 1. 按长度分组
    print("\n=== 按长度分组 ===")
    by_len = {}
    for i, f in enumerate(fs):
        by_len.setdefault(len(f), []).append((i + 1, f))
    for ln in sorted(by_len):
        print("  长度 %-3d : %d 帧" % (ln, len(by_len[ln])))

    # 2. 14 字节帧（最短的，很可能是心跳或简单命令）
    print("\n=== 14 字节帧（最短，最可能是简单命令）===")
    for idx, f in by_len.get(14, []):
        print("  帧%-2d: %s" % (idx, f.hex()))

    # 3. 两两异或，找共同加密模式
    print("\n=== 14 字节帧两两异或 ===")
    fs14 = [f for _i, f in by_len.get(14, [])]
    if len(fs14) >= 2:
        base = fs14[0]
        print("  基准: %s" % base.hex())
        for j, f in enumerate(fs14[1:], 2):
            x = bytes(a ^ b for a, b in zip(base, f))
            print("  ⊕帧%d: %s" % (j, x.hex()))
            # 差异位置
            diff = [k for k in range(len(x)) if x[k] != 0]
            print("        差异字节位置: %s" % diff)

    # 4. 找帧内「相同位置、不同值」的字节（说明是可变量）
    print("\n=== 同长度帧的逐字节取值变化 ===")
    for ln in (14, 18, 22):
        group = [f for _i, f in by_len.get(ln, [])]
        if len(group) < 3:
            continue
        print("\n  长度 %d（%d 帧）:" % (ln, len(group)))
        for pos in range(ln):
            vals = set(g[pos] for g in group)
            if len(vals) == 1:
                print("    位置%2d: 恒定 0x%02x" % (pos, list(vals)[0]))
            elif len(vals) <= 5:
                print("    位置%2d: 变化 %s" % (pos, sorted(vals)))
            else:
                print("    位置%2d: 高熵 (%d 种)" % (pos, len(vals)))


if __name__ == "__main__":
    main()
