# -*- coding: utf-8 -*-
"""验证：数据是否被会话密钥异或加密。

关键发现：
  每局有一个固定魔数，出现次数 == 帧数
  第1/2局: 8a543c7fac（5字节）
  第3/4局: 032a2c（3字节）
  第5局:   9ebdb58c（4字节）

假设：这是异或密钥 / 或者是每帧固定前缀
"""
import struct
import os
from collections import Counter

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


def find_magic(fs):
    """找每帧都有的最短固定前缀。"""
    if not fs:
        return None
    # 检查帧首 n 字节是否每帧相同
    for n in range(1, 9):
        cand = fs[0][:n]
        if all(f.startswith(cand) for f in fs if len(f) >= n):
            # 继续检查 n+1
            continue
        return fs[0][:n - 1] if n > 1 else None
    return fs[0][:8]


def main():
    for path, label, kind in CAPS:
        if not os.path.exists(path):
            continue
        fs = frames(load(path, kind))
        if not fs:
            continue
        print("\n" + "=" * 76)
        print("%s: %d 帧" % (label, len(fs)))
        print("=" * 76)

        # 1) 找公共前缀
        prefix = None
        for n in range(1, min(10, min(len(f) for f in fs)) + 1):
            cand = fs[0][:n]
            if all(f[:n] == cand for f in fs):
                prefix = cand
            else:
                break
        print("  公共前缀: %s (%d 字节)"
              % (prefix.hex() if prefix else "无",
                 len(prefix) if prefix else 0))

        # 2) 剥离前缀后看剩余的第一个字节
        if prefix:
            rest = [f[len(prefix):] for f in fs]
            c = Counter(r[0] for r in rest if r)
            print("  剥离前缀后的首字节分布:")
            for b, n in c.most_common(10):
                print("    0x%02x : %d" % (b, n))

            # 位域分析
            print("\n  剥离前缀后的位域:")
            for pos in range(0, min(16, min(len(r) for r in rest if r))):
                tags = Counter(r[pos] & 0xF for r in rest if len(r) > pos)
                vals = Counter(r[pos] >> 4 for r in rest if len(r) > pos)
                if not tags:
                    continue
                tag_s = "/".join("%x" % k for k, _ in tags.most_common(3))
                val_s = "/".join("%x" % k for k, _ in vals.most_common(5))
                print("    偏移%2d: 低4位=%-12s 高4位=%s" % (pos, tag_s, val_s))

            # 3) 异或验证：用前缀当密钥
            print("\n  异或测试（用前缀循环异或剩余数据）:")
            for f in fs[:4]:
                rest_b = f[len(prefix):]
                if not rest_b:
                    continue
                xored = bytes(rest_b[i] ^ prefix[i % len(prefix)]
                              for i in range(len(rest_b)))
                print("    原:   %s" % rest_b[:20].hex())
                print("    异或: %s" % xored[:20].hex())
                asc = "".join(chr(b) if 32 <= b < 127 else "." for b in xored)
                print("    asc:  %s" % asc[:40])
                print()


if __name__ == "__main__":
    main()
