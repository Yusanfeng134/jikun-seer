# -*- coding: utf-8 -*-
"""反汇编 MAIN_LOGIN_IN 定义区，还原协议命令号。

关键区域（Login2015, ABC @149560-149620）：
  f7110100 0400 f8110200 9716 f7110300 9816
  f8110000 0400 f9110200 9916 f9110300 9a16
  fa110100 009b16 fb110200 009c16 fc110100 ...

模式：XX 11 [NN] [00|01|02] ... 16
  XX = 指令（0xf7/0xf8/0xf9/0xfa/0xfb/0xfc）
  11 = 可能是 pushbyte/常量
  NN = 值
"""
import struct
import zlib
import os

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"

# ABC 指令表（关键项）
OP = {
    0x11: "iftrue",
    0x12: "iffalse",
    0x16: "getlocal?", 0x24: "pushbyte", 0x25: "pushshort",
    0x2d: "pushint", 0x2c: "pushstring",
    0x60: "getlex", 0x66: "getproperty", 0x61: "setproperty",
    0x68: "initproperty", 0x5d: "findpropstrict", 0x5e: "findproperty",
    0x4f: "callpropvoid", 0x46: "callproperty",
    0x30: "pushscope", 0x29: "pop", 0x2a: "dup",
    0x47: "returnvoid", 0x48: "returnvalue",
    0xa0: "add", 0xa1: "subtract", 0xa2: "multiply",
    0xa8: "bitand", 0xa9: "bitor", 0xaa: "bitxor",
    0xa5: "lshift", 0xa6: "rshift", 0xa7: "urshift",
    0xd0: "getlocal0", 0xd1: "getlocal1",
    0xd2: "getlocal2", 0xd3: "getlocal3",
    0xd4: "setlocal0", 0xd5: "setlocal1",
    0xd6: "setlocal2", 0xd7: "setlocal3",
    0x80: "coerce", 0x73: "convert_i", 0x70: "convert_s",
    0x75: "convert_d", 0x74: "convert_u", 0x76: "convert_b",
    0xf0: "debugline", 0xef: "debug", 0x08: "kill",
    0x07: "dxns?", 0x09: "label", 0x01: "nop",
    0x02: "bkpt?", 0x03: "throw", 0x04: "getsuper",
    0x06: "dxns", 0x10: "jump", 0x1b: "lookupswitch",
    0x1c: "pushwith", 0x1d: "popscope", 0x1e: "nextname",
    0x1f: "hasnext", 0x20: "pushnull", 0x21: "pushundefined",
    0x23: "nextvalue", 0x26: "pushtrue", 0x27: "pushfalse",
    0x28: "pushnan", 0x2b: "swap", 0x2e: "pushuint",
    0x2f: "pushdouble", 0x31: "pushnamespace",
    0x40: "newfunction", 0x41: "call", 0x42: "construct",
    0x43: "callmethod", 0x44: "callstatic", 0x45: "callsuper",
    0x49: "constructsuper", 0x4a: "constructprop",
    0x53: "applytype", 0x55: "newobject", 0x56: "newarray",
    0x57: "newactivation", 0x58: "newclass",
    0x64: "getglobalscope", 0x65: "getscopeobject",
    0x67: "getouterscope", 0x6a: "deleteproperty",
    0x6c: "getslot", 0x6d: "setslot",
    0x71: "esc_xelem", 0x72: "esc_xattr",
    0x78: "checkfilter", 0x82: "coerce_a", 0x83: "coerce_i",
    0x84: "coerce_d", 0x85: "coerce_s", 0x86: "astype",
    0x87: "astypelate", 0x88: "coerce_u", 0x89: "coerce_o",
    0x90: "negate", 0x91: "increment", 0x92: "inclocal",
    0x93: "decrement", 0x94: "declocal", 0x95: "typeof",
    0x96: "not", 0x97: "bitnot",
    0xab: "equals", 0xac: "strictequals",
    0xad: "lessthan", 0xae: "lessequals",
    0xaf: "greaterthan", 0xb0: "greaterequals",
    0xc0: "increment_i", 0xc1: "decrement_i",
    0xc4: "negate_i", 0xc5: "add_i", 0xc6: "subtract_i",
    0xc7: "multiply_i",
}

# 有 u30 操作数的指令
HAS_U30 = {0x14, 0x08, 0x1f, 0x03, 0x5d, 0x5e, 0x60, 0x61, 0x66,
           0x68, 0x6a, 0x6c, 0x6d, 0x6e, 0x6f, 0x80, 0x82, 0x83,
           0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x2c, 0x2d, 0x2e,
           0x2f, 0x31, 0x32, 0x40, 0x41, 0x42, 0x43, 0x44, 0x45,
           0x46, 0x47 if False else 0x4a, 0x4c, 0x4f, 0x53, 0x55,
           0x56, 0x58, 0x59, 0x5a, 0x62, 0x63, 0x92, 0x94,
           0xc2, 0xc3, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16,
           0x17, 0x18, 0x19, 0x1a}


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


def disasm(abc, start, length=200, strings=None, ints=None):
    out = []
    p = start
    end = min(len(abc), start + length)
    while p < end:
        op = abc[p]
        name = OP.get(op, "0x%02x" % op)
        line = "@%d %-14s" % (p, name)
        p += 1
        if op in (0x24,):        # pushbyte
            if p < len(abc):
                line += " %d (0x%02x)" % (abc[p], abc[p])
                p += 1
        elif op == 0x25:         # pushshort
            if p + 2 <= len(abc):
                v = struct.unpack("<h", abc[p:p + 2])[0]
                line += " %d" % v
                p += 2
        elif op in (0x2c,):      # pushstring
            v, p2 = u30_at(abc, p)
            p = p2
            s = "?"
            if strings and 0 < v <= len(strings):
                s = strings[v - 1].decode("ascii", "replace")[:24]
            line += " #%d %r" % (v, s)
        elif op in (0x2d, 0x2e, 0x62, 0x63, 0x14, 0x08, 0x1f, 0x03,
                    0x80, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
                    0x50, 0x51, 0x52, 0x40, 0x41, 0x42, 0x43, 0x44,
                    0x45, 0x46, 0x4a, 0x4c, 0x4f, 0x53, 0x55, 0x56,
                    0x58, 0x59, 0x5a, 0x49, 0x6c, 0x6d, 0x6a,
                    0x6e, 0x6f, 0x31, 0x32, 0x57, 0x5b, 0x5c,
                    0x92, 0x94, 0xc2, 0xc3, 0x1c, 0x1d, 0x1e,
                    0x2f, 0x65, 0x67, 0x88, 0x89, 0x47 if False else 0x10):
            v, p2 = u30_at(abc, p)
            line += " %d" % v
            p = p2
        elif op in (0x11, 0x12, 0x13, 0x15, 0x16, 0x17, 0x18, 0x19,
                    0x1a, 0x0c, 0x0d, 0x0e, 0x0f):
            if p + 2 <= len(abc):
                v = struct.unpack("<h", abc[p:p + 2])[0]
                line += " %d" % v
                p += 2
        out.append(line)
    return out


def main():
    body = load("Login2015.swf")
    st, ln = find_abc(body)
    abc = body[st:st + ln]

    # 重新解析常量池以获取 strings
    flags = struct.unpack("<I", abc[:4])[0]
    p = 4
    if flags & 1:
        e = abc.find(b"\x00", p)
        p = e + 1
    p += 4

    def u30():
        nonlocal p
        v, p2 = u30_at(abc, p)
        p = p2
        return v

    n = u30()
    ints = [u30() for _ in range(max(0, n - 1))]
    n = u30()
    uints = [u30() for _ in range(max(0, n - 1))]
    n = u30()
    for _ in range(max(0, n - 1)):
        p += 8
    n = u30()
    strings = []
    for _ in range(max(0, n - 1)):
        sl = u30()
        strings.append(abc[p:p + sl])
        p += sl

    print("常量池: int=%d string=%d" % (len(ints), len(strings)))

    # 反汇编关键区域
    targets = [
        (149560, "MAIN_LOGIN_IN 定义区"),
        (154440, "登录命令区"),
        (108400, "命令常量表1"),
        (160760, "命令使用点"),
    ]
    for start, label in targets:
        print("\n" + "=" * 78)
        print("%s  @%d" % (label, start))
        print("=" * 78)
        for line in disasm(abc, start, 180, strings, ints):
            print("  " + line)


if __name__ == "__main__":
    main()
