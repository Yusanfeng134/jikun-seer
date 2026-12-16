# -*- coding: utf-8 -*-
"""定位 MAIN_LOGIN_IN 等协议命令的实际编码。

思路：
  1. 找到字符串索引
  2. 在 ABC 字节码里搜该索引
  3. 看它周围的 pushbyte/pushint（命令号）
"""
import os
import re
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"

KEYWORDS = [b"MAIN_LOGIN_IN", b"GET_VERIFCODE", b"COMMEND_ONLINE",
            b"RANGE_ONLINE", b"CREATE_ROLE", b"SYS_ROLE",
            b"addCmdListener", b"dispatchCmd", b"S2B",
            b"get_URL_Session", b"isSocketOpen"]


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


def parse_pool(abc):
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


def enc_u30(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def main():
    for swf in ("Login2015.swf", "RobotCoreDLL_dec.swf"):
        body = load(swf)
        st, ln = find_abc(body)
        if not st:
            print("%s: 无 DoABC" % swf)
            continue
        abc = body[st:st + ln]
        ints, uints, doubles, strings, pool_end = parse_pool(abc)
        print("\n" + "=" * 78)
        print("%s : ABC %d 字节, int=%d string=%d, 池结束 @%d"
              % (swf, len(abc), len(ints), len(strings), pool_end))
        print("=" * 78)

        idx_map = {}
        for i, s in enumerate(strings):
            if s in KEYWORDS:
                idx_map[s.decode()] = i + 1

        print("\n关键词索引:")
        for k, v in idx_map.items():
            print("  %-22s = %d" % (k, v))

        # 在字节码区搜索
        print("\n引用位置:")
        for k, v in idx_map.items():
            pat = enc_u30(v)
            hits = []
            i = pool_end
            while i < len(abc) - len(pat):
                j = abc.find(pat, i)
                if j < 0:
                    break
                hits.append(j)
                i = j + 1
                if len(hits) > 15:
                    break
            if hits:
                print("  %-22s idx=%-6d 命中 %d 处: %s"
                      % (k, v, len(hits), hits[:8]))
                for h in hits[:3]:
                    seg = abc[max(0, h - 16):h + 16]
                    print("      @%d: %s" % (h, seg.hex()))

        # 找 MODE 常量（协议模式）
        print("\nMODE 相关字符串:")
        for i, s in enumerate(strings):
            if b"MODE" in s and len(s) < 30:
                print("  [%d] %s" % (i + 1, s.decode("ascii", "replace")))


if __name__ == "__main__":
    main()
