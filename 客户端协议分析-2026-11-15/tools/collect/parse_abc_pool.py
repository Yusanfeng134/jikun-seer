# -*- coding: utf-8 -*-
"""解析 SWF 的 ABC 字节码，提取 encode32/decode32 附近的数值常量。

AS3 SWF 结构：
  DoABC 标签 = [tagCode/len 2字节][flags 4][name][ABC 数据]
  ABC 数据 = [minor 2][major 2][常量池...]
  常量池 = [int_count][ints][uint_count][uints][double_count][doubles]
           [string_count][strings][namespace...]
"""
import os
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d[8:]
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return zlib.decompress(d[i:])
    return d


def read_u30(buf, pos):
    v = 0
    for i in range(5):
        b = buf[pos + i]
        v |= (b & 0x7F) << (7 * i)
        if not (b & 0x80):
            return v, pos + i + 1
    return v, pos + 5


def find_doabc(body):
    """找到 DoABC 标签。"""
    poss = []
    i = 0
    while i < len(body) - 2:
        code = body[i] >> 3 if False else None
        # SWF tag: 10 bits code, 6 bits length
        v = struct.unpack("<H", body[i:i + 2])[0]
        tag = v >> 6
        length = v & 0x3F
        pos = i + 2
        if length == 0x3F:
            if pos + 4 > len(body):
                break
            length = struct.unpack("<I", body[pos:pos + 4])[0]
            pos += 4
        if tag == 82:  # DoABC
            poss.append((pos, length))
        i = pos + length
    return poss


def parse_abc_pool(body, start, length):
    """解析 ABC 常量池，返回 (ints, uints, doubles, strings)。"""
    end = start + length
    p = start
    if p + 4 > end:
        return None
    flags = struct.unpack("<I", body[p:p + 4])[0]
    p += 4
    minor, major = struct.unpack("<HH", body[p:p + 4])
    p += 4

    def pool():
        nonlocal p
        n, p = read_u30(body, p)
        return n

    # ints
    n_int = pool()
    ints = []
    for _ in range(max(0, n_int - 1)):
        if p >= end:
            break
        v, p = read_u30(body, p)
        ints.append(v)
    # uints
    n_uint = pool()
    uints = []
    for _ in range(max(0, n_uint - 1)):
        if p >= end:
            break
        v, p = read_u30(body, p)
        uints.append(v)
    # doubles
    n_dbl = pool()
    doubles = []
    for _ in range(max(0, n_dbl - 1)):
        if p + 8 > end:
            break
        v = struct.unpack("<d", body[p:p + 8])[0]
        p += 8
        doubles.append(v)
    # strings
    n_str = pool()
    strings = []
    for _ in range(max(0, n_str - 1)):
        if p >= end:
            break
        ln, p = read_u30(body, p)
        s = body[p:p + ln]
        p += ln
        strings.append(s)
    return ints, uints, doubles, strings


def main():
    body = load("RobotCoreDLL_dec.swf")
    tags = find_doabc(body)
    print("DoABC 标签数量: %d" % len(tags))

    for idx, (st, ln) in enumerate(tags):
        try:
            pool = parse_abc_pool(body, st, ln)
        except Exception as e:  # noqa: BLE001
            print("  [%d] 解析失败: %s" % (idx, e))
            continue
        if not pool:
            continue
        ints, uints, doubles, strings = pool
        print("\n" + "=" * 70)
        print("DoABC[%d] @%d len=%d" % (idx, st, ln))
        print("  ints=%d uints=%d doubles=%d strings=%d"
              % (len(ints), len(uints), len(doubles), len(strings)))
        # 找 encode32 标记
        found = False
        for i, s in enumerate(strings):
            if s in (b"encode32", b"decode32", b"HEAD_LENGTH",
                     b"PACKAGE_MAX", b"MSG_FIRST_TOKEN_LEN"):
                print("    string[%d] = %r" % (i, s.decode("ascii", "replace")))
                found = True
        if found:
            # 打印所有 int 常量（这些可能是长度/校验相关）
            print("\n    --- int 常量池（%d 个）---" % len(ints))
            for k in range(0, min(len(ints), 120), 12):
                print("     ", ints[k:k + 12])
            print("\n    --- uint 常量池（%d 个）---" % len(uints))
            for k in range(0, min(len(uints), 120), 12):
                print("     ", uints[k:k + 12])
            print("\n    --- double 常量池（%d 个，前40）---" % len(doubles))
            for k in range(0, min(len(doubles), 40), 8):
                print("     ", ["%.3g" % d for d in doubles[k:k + 8]])


if __name__ == "__main__":
    main()
