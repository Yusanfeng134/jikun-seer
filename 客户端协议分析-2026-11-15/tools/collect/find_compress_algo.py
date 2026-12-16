# -*- coding: utf-8 -*-
"""定位 encode32 的实际实现：同时包含 pushbyte 5/7/8、bitand、shift 的方法体。

ABC 关键常量：
  5  = 每 5 bit 一组
  7  = 7 位掩码
  8  = 每 8 bit 一组
  0x7F = 7 位全 1
  63 = 6 位掩码
  64 = 6 bit 一组
"""
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"

# ABC 关键指令
I_GETPROPERTY = 0x66
I_SETPROPERTY = 0x61
I_FINDPROPERTY = 0x5e
I_GETLEX = 0x60
I_PUSHBYTE = 0x24
I_PUSHSHORT = 0x25
I_PUSHINT = 0x2d
I_GETLOCAL0 = 0xd0
I_BITAND = 0xa8
I_BITOR = 0xa9
I_BITXOR = 0xaa
I_LSHIFT = 0xa5
I_RSHIFT = 0xa6
I_URSHIFT = 0xa7
I_RETURNVALUE = 0x48


def load(name):
    p = FLASH + "\\" + name
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    return d


def get_abc():
    body = load("RobotCoreDLL_dec.swf")
    nbits = body[8] >> 3
    rectbytes = (5 + nbits * 4 + 7) // 8
    pos = 8 + rectbytes + 4
    while pos + 2 <= len(body):
        v = struct.unpack("<H", body[pos:pos + 2])[0]
        code = v >> 6
        length = v & 0x3F
        p = pos + 2
        if length == 0x3F:
            length = struct.unpack("<I", body[p:p + 4])[0]
            p += 4
        if code == 82:
            return body[p:p + length]
        if code == 0:
            break
        pos = p + length
    return None


def main():
    abc = get_abc()
    print("ABC 大小: %d" % len(abc))

    # 统计指令频率（在方法体区域，约后 60%）
    start = int(len(abc) * 0.40)
    region = abc[start:]
    print("方法体区域: @%d 起, %d 字节" % (start, len(region)))

    from collections import Counter
    cnt = Counter(region)
    print("\n最常见的字节（前 20）:")
    for b, n in cnt.most_common(20):
        print("  0x%02x (%3d): %d 次" % (b, b, n))

    # 搜索特征序列：pushbyte 5 后跟 bitand
    print("\n" + "=" * 72)
    print("搜索压缩算法特征序列")
    print("=" * 72)
    patterns = {
        "pushbyte5 + bitand": bytes([I_PUSHBYTE, 5, I_BITAND]),
        "pushbyte7 + bitand": bytes([I_PUSHBYTE, 7, I_BITAND]),
        "pushbyte8 + bitand": bytes([I_PUSHBYTE, 8, I_BITAND]),
        "pushbyte6 + bitand": bytes([I_PUSHBYTE, 6, I_BITAND]),
        "bitand + pushbyte5": bytes([I_BITAND, I_PUSHBYTE, 5]),
        "pushbyte24": bytes([I_PUSHBYTE, 24]),
        "pushbyte32": bytes([I_PUSHBYTE, 32]),
        "pushbyte64": bytes([I_PUSHBYTE, 64]),
        "pushshort0x7f00": bytes([I_PUSHSHORT, 0x00, 0x7f]),
        "lshift": bytes([I_LSHIFT]),
        "urshift": bytes([I_URSHIFT]),
    }
    for name, pat in patterns.items():
        hits = []
        i = 0
        while True:
            j = region.find(pat, i)
            if j < 0 or len(hits) > 12:
                break
            hits.append(start + j)
            i = j + 1
        print("  %-22s 命中 %-3d %s"
              % (name, len(hits), hits[:6]))

    # 找包含大量移位+掩码的密集区
    print("\n" + "=" * 72)
    print("位运算密集区（滑动窗口 64 字节）")
    print("=" * 72)
    bitops = {I_BITAND, I_BITOR, I_BITXOR, I_LSHIFT, I_RSHIFT, I_URSHIFT}
    best = []
    win = 64
    for i in range(0, len(region) - win, 16):
        chunk = region[i:i + win]
        n = sum(1 for b in chunk if b in bitops)
        if n >= 6:
            best.append((n, start + i))
    best.sort(reverse=True)
    for n, off in best[:12]:
        print("  @%d  位运算 %d 次" % (off, n))
        seg = abc[off - 40:off + 80]
        print("      hex: %s" % seg.hex())
        print("      asc: %s" % "".join(
            chr(c) if 32 <= c < 127 else "." for c in seg))
        print()


if __name__ == "__main__":
    main()
