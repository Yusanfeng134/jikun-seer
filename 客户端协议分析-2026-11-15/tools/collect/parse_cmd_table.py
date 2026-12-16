# -*- coding: utf-8 -*-
"""解析完整的协议命令表。

从 Login2015 的 @149560 区域提取：
  每个命令 = [序号字符串索引][命令值]
  模式: f7 11 0100 97 16 | 07 01 98 16 | 07 01 99 16 ...

关键：字符串池里命令名是连续的，索引 2840..2890
"""
import struct
import zlib
import os

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return d[:i] + zlib.decompress(d[i:])
    return d


def find_abc(body):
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
            return p, length
        if code == 0:
            break
        pos = p + length
    return None, None


def u30_at(b, p):
    v = 0
    for i in range(5):
        c = b[p + i]
        v |= (c & 0x7F) << (7 * i)
        if not (c & 0x80):
            return v, p + i + 1
    return v, p + 5


def parse_pool(abc):
    flags = struct.unpack("<I", abc[:4])[0]
    p = 4
    if flags & 1:
        e = abc.find(b"\x00", p)
        p = e + 1
    p += 4
    n, p = u30_at(abc, p)
    ints = []
    for _ in range(max(0, n - 1)):
        v, p = u30_at(abc, p)
        ints.append(v)
    n, p = u30_at(abc, p)
    uints = []
    for _ in range(max(0, n - 1)):
        v, p = u30_at(abc, p)
        uints.append(v)
    n, p = u30_at(abc, p)
    doubles = []
    for _ in range(max(0, n - 1)):
        doubles.append(struct.unpack("<d", abc[p:p + 8])[0])
        p += 8
    n, p = u30_at(abc, p)
    strings = []
    for _ in range(max(0, n - 1)):
        sl, p = u30_at(abc, p)
        strings.append(abc[p:p + sl])
        p += sl
    return ints, uints, doubles, strings, p


def main():
    body = load("Login2015.swf")
    st, ln = find_abc(body)
    abc = body[st:st + ln]
    ints, uints, doubles, strings, pool_end = parse_pool(abc)
    print("Login2015: int=%d string=%d" % (len(ints), len(strings)))

    # 打印索引 2830-2900 的字符串（命令名区）
    print("\n" + "=" * 78)
    print("字符串池 2830-2900（命令名区）")
    print("=" * 78)
    for i in range(2829, min(2900, len(strings))):
        s = strings[i]
        try:
            txt = s.decode("ascii")
        except Exception:  # noqa: BLE001
            txt = repr(s[:20])
        print("  [%d] %s" % (i + 1, txt))

    # 反汇编整个命令定义区
    print("\n" + "=" * 78)
    print("命令定义区反汇编 @149560-149800")
    print("=" * 78)
    p = 149560
    end = 149800
    while p < end:
        op = abc[p]
        addr = p
        p += 1
        # 处理有操作数的指令
        if op == 0x24 and p < len(abc):        # pushbyte
            print("  @%d pushbyte %d (0x%02x)" % (addr, abc[p], abc[p]))
            p += 1
        elif op == 0x16:                        # 可能是 getlocal 变体
            v, p = u30_at(abc, p)
            print("  @%d getlocal? %d" % (addr, v))
        elif op == 0x11:                        # iftrue
            if p + 2 <= len(abc):
                v = struct.unpack("<h", abc[p:p + 2])[0]
                print("  @%d iftrue %d" % (addr, v))
                p += 2
        elif op in (0x2c,):
            v, p = u30_at(abc, p)
            s = strings[v - 1][:24] if 0 < v <= len(strings) else b"?"
            print("  @%d pushstring #%d %r" % (addr, v, s))
        elif op in (0x2d, 0x2e, 0x62, 0x63, 0x14, 0x08, 0x1f, 0x03,
                    0x60, 0x61, 0x66, 0x68, 0x5d, 0x5e, 0x4f, 0x46,
                    0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x4a, 0x4c,
                    0x53, 0x55, 0x56, 0x58, 0x59, 0x5a, 0x6c, 0x6d,
                    0x80, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
                    0x92, 0x94, 0xc2, 0xc3):
            v, p = u30_at(abc, p)
            print("  @%d op0x%02x %d" % (addr, op, v))
        elif op in (0x11, 0x12, 0x13, 0x15, 0x17, 0x18, 0x19, 0x1a):
            if p + 2 <= len(abc):
                v = struct.unpack("<h", abc[p:p + 2])[0]
                print("  @%d branch 0x%02x %d" % (addr, op, v))
                p += 2
        else:
            if op in (0x07,):
                v, p = u30_at(abc, p)
                print("  @%d op0x%02x %d" % (addr, op, v))
            else:
                print("  @%d op0x%02x" % (addr, op))


if __name__ == "__main__":
    main()
