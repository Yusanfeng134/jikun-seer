# -*- coding: utf-8 -*-
"""反汇编 encode32 附近的方法体，还原真实算法。

ABC 指令速查：
  0xd0-0xd6 multiname
  0x60 getproperty
  0x61 setproperty
  0x66 getlex
  0x68 initproperty
  0x20 pushbyte   (1 字节操作数)
  0x24 pushbyte
  0x25 pushshort
  0x2c pushint
  0x27 pushuint
  0x2a pushdouble
  0x14 getlocal (u30)
  0x15 getlocal0
  0x16 getlocal1
  0x17 getlocal2
  0x18 getlocal3
  0x28 pushint (u30)
  0x47 returnvoid
  0x48 returnvalue
  0xa0 add
  0xa1 subtract
  0xa2 multiply
  0xa3 divide
  0xa8 bitand
  0xa9 bitor
  0xaa bitxor
  0xa5 bitwiseand
  0xa6 bitwiseor
  0xa7 bitwisexor
  0xb0 lshift
  0xb1 rshift
  0xa4% sshift
"""
import os
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"

OPCODES = {
    0x03: "throw", 0x04: "getsuper", 0x05: "setsuper", 0x06: "dxns",
    0x08: "kill", 0x09: "label", 0x0c: "ifnlt", 0x0d: "ifnle",
    0x0e: "ifngt", 0x0f: "ifnge", 0x10: "jump", 0x11: "iftrue",
    0x12: "iffalse", 0x13: "ifeq", 0x14: "ifne", 0x15: "iflt",
    0x16: "ifle", 0x17: "ifgt", 0x18: "ifge", 0x19: "ifstricteq",
    0x1a: "ifstrictne", 0x1b: "lookupswitch", 0x1c: "pushwith",
    0x1d: "popscope", 0x1e: "nextname", 0x1f: "hasnext",
    0x20: "pushnull", 0x21: "pushundefined", 0x23: "nextvalue",
    0x24: "pushbyte", 0x25: "pushshort", 0x26: "pushtrue",
    0x27: "pushfalse", 0x28: "pushnan", 0x29: "pop", 0x2a: "dup",
    0x2b: "swap", 0x2c: "pushstring", 0x2d: "pushint",
    0x2e: "pushuint", 0x2f: "pushdouble", 0x30: "pushscope",
    0x31: "pushnamespace", 0x32: "hasnext2", 0x40: "newfunction",
    0x41: "call", 0x42: "construct", 0x43: "callmethod",
    0x44: "callstatic", 0x45: "callsuper", 0x46: "callproperty",
    0x47: "returnvoid", 0x48: "returnvalue", 0x49: "constructsuper",
    0x4a: "constructprop", 0x4c: "callproplex",
    0x4e: "callsupervoid", 0x4f: "callpropvoid",
    0x50: "sxi1", 0x51: "sxi8", 0x52: "sxi16",
    0x53: "applytype", 0x55: "newobject", 0x56: "newarray",
    0x57: "newactivation", 0x58: "newclass", 0x59: "getdescendants",
    0x5a: "newcatch", 0x5d: "findpropstrict", 0x5e: "findproperty",
    0x5f: "finddef", 0x60: "getlex", 0x61: "setproperty",
    0x62: "getlocal", 0x63: "setlocal", 0x64: "getglobalscope",
    0x65: "getscopeobject", 0x66: "getproperty", 0x67: "getouterscope",
    0x68: "initproperty", 0x6a: "deleteproperty", 0x6c: "getslot",
    0x6d: "setslot", 0x6e: "getglobalslot", 0x6f: "setglobalslot",
    0x70: "convert_s", 0x71: "esc_xelem", 0x72: "esc_xattr",
    0x73: "convert_i", 0x74: "convert_u", 0x75: "convert_d",
    0x76: "convert_b", 0x78: "checkfilter", 0x80: "coerce",
    0x81: "coerce_b", 0x82: "coerce_a", 0x83: "coerce_i",
    0x84: "coerce_d", 0x85: "coerce_s", 0x86: "astype",
    0x87: "astypelate", 0x88: "coerce_u", 0x89: "coerce_o",
    0x90: "negate", 0x91: "increment", 0x92: "inclocal",
    0x93: "decrement", 0x94: "declocal", 0x95: "typeof",
    0x96: "not", 0x97: "bitnot", 0xa0: "add", 0xa1: "subtract",
    0xa2: "multiply", 0xa3: "divide", 0xa4: "modulo",
    0xa5: "lshift", 0xa6: "rshift", 0xa7: "urshift",
    0xa8: "bitand", 0xa9: "bitor", 0xaa: "bitxor",
    0xab: "equals", 0xac: "strictequals", 0xad: "lessthan",
    0xae: "lessequals", 0xaf: "greaterthan", 0xb0: "greaterequals",
    0xb1: "instanceof", 0xb2: "istype", 0xb3: "istypelate",
    0xb4: "in", 0xc0: "increment_i", 0xc1: "decrement_i",
    0xc2: "inclocal_i", 0xc3: "declocal_i", 0xc4: "negate_i",
    0xc5: "add_i", 0xc6: "subtract_i", 0xc7: "multiply_i",
    0xd0: "getlocal0", 0xd1: "getlocal1", 0xd2: "getlocal2",
    0xd3: "getlocal3", 0xd4: "setlocal0", 0xd5: "setlocal1",
    0xd6: "setlocal2", 0xd7: "setlocal3",
    0xef: "debug", 0xf0: "debugline", 0xf1: "debugfile",
    0xf2: "bkpt", 0xf3: "bkptline",
}


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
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


def main():
    body = load("RobotCoreDLL_dec.swf")
    st, ln = find_abc(body)
    print("DoABC @ %d len=%d" % (st, ln))

    # 已知 encode32 引用位置（从上次分析）
    for center, name in ((1454494, "encode32"),
                         (1455183, "decode32"),
                         (1451921, "PACKAGE_MAX/HEAD_LENGTH")):
        print("\n" + "=" * 76)
        print("%s 邻域字节码 @%d" % (name, center))
        print("=" * 76)
        s = max(0, center - 80)
        e = min(len(body), center + 200)
        seg = body[s:e]
        print("  hex: %s" % seg.hex())
        print("  asc: %s" % "".join(
            chr(c) if 32 <= c < 127 else "." for c in seg))


if __name__ == "__main__":
    main()
