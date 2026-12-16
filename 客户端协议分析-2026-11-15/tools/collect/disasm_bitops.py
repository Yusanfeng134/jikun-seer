# -*- coding: utf-8 -*-
"""搜索 pushint/pushshort 形式的掩码常量（压缩算法特征）。

意图：找 encode32/decode32 的真实实现。
线索：位运算密集区 @1321752 有 pushbyte 1/2 + rshift + bitand
      这是「按 bit 拆分」的模式
"""
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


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


def parse_pool(abc):
    """返回 ints, doubles, strings。"""
    flags = struct.unpack("<I", abc[:4])[0]
    p = 4
    if flags & 1:
        e = abc.find(b"\x00", p)
        p = e + 1
    p += 4

    def u30():
        nonlocal p
        v = 0
        for i in range(5):
            b = abc[p + i]
            v |= (b & 0x7F) << (7 * i)
            if not (b & 0x80):
                p += i + 1
                return v
        p += 5
        return v

    n = u30()
    ints = [u30() for _ in range(max(0, n - 1))]
    n = u30()
    uints = [u30() for _ in range(max(0, n - 1))]
    n = u30()
    doubles = []
    for _ in range(max(0, n - 1)):
        doubles.append(struct.unpack("<d", abc[p:p + 8])[0])
        p += 8
    n = u30()
    strings = []
    for _ in range(max(0, n - 1)):
        sl = u30()
        strings.append(abc[p:p + sl])
        p += sl
    return ints, uints, doubles, strings, p


def main():
    abc = get_abc()
    ints, uints, doubles, strings, pool_end = parse_pool(abc)
    print("常量池: int=%d string=%d, 池结束 @%d" % (len(ints), len(strings), pool_end))

    # 反汇编 helper
    def u30_at(buf, pos):
        v = 0
        for i in range(5):
            b = buf[pos + i]
            v |= (b & 0x7F) << (7 * i)
            if not (b & 0x80):
                return v, pos + i + 1
        return v, pos + 5

    def disasm(start, length=160):
        """极简反汇编，只处理常见指令。"""
        out = []
        p = start
        end = min(len(abc), start + length)
        while p < end:
            op = abc[p]
            item = "%-16s" % "@%d:0x%02x" % (p, op)
            if op in (0x24,):        # pushbyte
                out.append("pushbyte %d" % (abc[p + 1] if p + 1 < len(abc) else 0))
                p += 2
            elif op in (0x25,):      # pushshort
                v = struct.unpack("<h", abc[p + 1:p + 3])[0]
                out.append("pushshort %d" % v)
                p += 3
            elif op in (0x2d,):      # pushint
                v, _ = u30_at(abc, p + 1)
                out.append("pushint %d" % v)
                p += 1 + len(bytes([v & 0x7F]))
                while v > 0x7F:
                    v >>= 7
                    p += 1
            elif op in (0x2c,):      # pushstring
                v, np = u30_at(abc, p + 1)
                s = strings[v - 1] if 0 < v <= len(strings) else b"?"
                out.append("pushstring %r" % s.decode("ascii", "replace")[:20])
                p = np
            elif op in (0x28,):      # pushdouble
                v, np = u30_at(abc, p + 1)
                d = doubles[v - 1] if 0 < v <= len(doubles) else 0
                out.append("pushdouble %g" % d)
                p = np
            elif op in (0x66, 0x61, 0x60, 0x68, 0x5d, 0x5e, 0x4f, 0x46):
                names = {0x66: "getproperty", 0x61: "setproperty",
                         0x60: "getlex", 0x68: "initproperty",
                         0x5d: "findpropstrict", 0x5e: "findproperty",
                         0x4f: "callpropvoid", 0x46: "callproperty"}
                v, np = u30_at(abc, p + 1)
                out.append("%s #%d" % (names[op], v))
                p = np
            elif op in (0x14, 0x62, 0x08, 0x1f, 0x03):
                names = {0x14: "getlocal", 0x62: "setlocal", 0x08: "kill",
                         0x1f: "hasnext", 0x03: "throw"}
                v, np = u30_at(abc, p + 1)
                out.append("%s %d" % (names[op], v))
                p = np
            else:
                simple = {
                    0x01: "nop", 0x0b: "nop2", 0x02: "thin",
                    0x04: "getsuper?", 0x30: "pushscope", 0x29: "pop",
                    0x2a: "dup", 0x2b: "swap", 0x47: "returnvoid",
                    0x48: "returnvalue", 0x70: "convert_s",
                    0x73: "convert_i", 0x75: "convert_d",
                    0x74: "convert_u", 0x96: "not", 0x97: "bitnot",
                    0xa0: "add", 0xa1: "subtract", 0xa2: "multiply",
                    0xa3: "divide", 0xa5: "lshift", 0xa6: "rshift",
                    0xa7: "urshift", 0xa8: "bitand", 0xa9: "bitor",
                    0xaa: "bitxor", 0xd0: "getlocal0", 0xd1: "getlocal1",
                    0xd2: "getlocal2", 0xd3: "getlocal3",
                    0xd4: "setlocal0", 0xd5: "setlocal1",
                    0xd6: "setlocal2", 0xd7: "setlocal3",
                    0x80: "coerce", 0x82: "coerce_a", 0x85: "coerce_s",
                    0x73: "convert_i",
                }
                if op in simple:
                    out.append(simple[op])
                    p += 1
                    # coerce 有操作数
                    if op in (0x80, 0x82, 0x85):
                        v, p = u30_at(abc, p)
                else:
                    out.append("?(0x%02x)" % op)
                    p += 1
        return out

    print("\n" + "=" * 76)
    print("反汇编 @1321752（位运算密集区）")
    print("=" * 76)
    for i, line in enumerate(disasm(1321752, 120)):
        print("  %2d. %s" % (i, line))

    print("\n" + "=" * 76)
    print("反汇编 @968328")
    print("=" * 76)
    for i, line in enumerate(disasm(968328, 100)):
        print("  %2d. %s" % (i, line))

    print("\n" + "=" * 76)
    print("反汇编 @849288")
    print("=" * 76)
    for i, line in enumerate(disasm(849288, 100)):
        print("  %2d. %s" % (i, line))


if __name__ == "__main__":
    main()
