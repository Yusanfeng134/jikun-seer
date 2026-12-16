# -*- coding: utf-8 -*-
"""定位 SocketEncryptImplNew 的实现，还原包头格式和加密。

关键字段：packHead / pack / parseData / _headInfo / ZigZag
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
    for _ in range(max(0, n - 1)):
        _v, p = u30_at(abc, p)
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
    return ints, doubles, strings, p


def main():
    body = load("RobotCoreDLL_dec.swf")
    st, ln = find_abc(body)
    abc = body[st:st + ln]
    ints, doubles, strings, pool_end = parse_pool(abc)
    print("ABC %d 字节, int=%d string=%d, 池结束@%d"
          % (len(abc), len(ints), len(strings), pool_end))

    keys = [b"SocketEncryptImplNew", b"packHead", b"_headInfo",
            b"parseData", b"ZigZag", b"_chunkBuffer", b"_packageLen",
            b"_sendBodyLen", b"_dataLen", b"onData"]
    idx = {}
    for i, s in enumerate(strings):
        if s in keys:
            idx[s.decode()] = i + 1

    print("\n关键词索引:")
    for k, v in idx.items():
        print("  %-24s = %d" % (k, v))

    print("\n引用位置（在方法体区）:")
    for k, v in idx.items():
        pat = enc_u30(v)
        hits = []
        i = pool_end
        while i < len(abc) - len(pat):
            j = abc.find(pat, i)
            if j < 0:
                break
            hits.append(j)
            i = j + 1
            if len(hits) > 12:
                break
        if hits:
            print("  %-24s 命中 %d: %s" % (k, len(hits), hits[:8]))

    # 找 packHead 的定义区（引用最多的地方）
    print("\n" + "=" * 78)
    print("packHead 邻域字节码")
    print("=" * 78)
    if "packHead" in idx:
        pat = enc_u30(idx["packHead"])
        allhits = []
        i = pool_end
        while i < len(abc) - len(pat):
            j = abc.find(pat, i)
            if j < 0:
                break
            allhits.append(j)
            i = j + 1
        print("  共 %d 处" % len(allhits))
        for h in allhits[:6]:
            seg = abc[max(0, h - 32):h + 48]
            print("\n  @%d" % h)
            print("    hex: %s" % seg.hex())

    # 打印 double 常量（可能有加密相关）
    print("\n" + "=" * 78)
    print("double 常量（前 40）")
    print("=" * 78)
    for i in range(0, min(40, len(doubles)), 8):
        print("  ", ["%.6g" % x for x in doubles[i:i + 8]])

    # 打印 int 常量（找 32/64/0x0F 等）
    print("\n" + "=" * 78)
    print("关键 int 常量")
    print("=" * 78)
    special = {32: "32位", 64: "64位", 15: "0xF", 16: "16位",
               24: "24位", 8: "8位", 4: "4位", 255: "0xFF",
               65535: "0xFFFF", 0xFFFFFFFF: "全1"}
    for v, desc in special.items():
        if v in ints:
            print("  %-12d (0x%-10x) 索引 %d : %s"
                  % (v, v, ints.index(v) + 1, desc))


if __name__ == "__main__":
    main()
