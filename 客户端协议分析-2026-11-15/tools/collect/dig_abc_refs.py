# -*- coding: utf-8 -*-
"""稳健方案：不完整解析 ABC 结构，而是：
  1. 解析常量池（已验证正确）
  2. 找到关键词字符串的索引
  3. 在 ABC 数据里搜这些索引的 u30 字节表示
  4. 反查附近的 int 常量索引 → 得到实际数值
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


def enc_u30(v):
    """把整数编码成 u30 字节序列。"""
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
    body = load("RobotCoreDLL_dec.swf")
    st, ln = find_abc(body)
    d = body[st:st + ln]
    flags = struct.unpack("<I", d[:4])[0]
    pos = 4
    if flags & 1:
        e = d.find(b"\x00", pos)
        pos = e + 1
    p = pos + 4  # minor+major

    def u30():
        nonlocal p
        v = 0
        for i in range(5):
            b = d[p + i]
            v |= (b & 0x7F) << (7 * i)
            if not (b & 0x80):
                p += i + 1
                return v
        p += 5
        return v

    # int
    n = u30()
    ints = []
    for _ in range(max(0, n - 1)):
        ints.append(u30())
    # uint
    n = u30()
    uints = [u30() for _ in range(max(0, n - 1))]
    # double
    n = u30()
    doubles = []
    for _ in range(max(0, n - 1)):
        doubles.append(struct.unpack("<d", d[p:p + 8])[0])
        p += 8
    # string
    n = u30()
    strings = []
    for _ in range(max(0, n - 1)):
        sl = u30()
        strings.append(d[p:p + sl])
        p += sl

    print("常量池: int=%d uint=%d double=%d string=%d"
          % (len(ints), len(uints), len(doubles), len(strings)))

    # 关键词 → 字符串索引（ABC 字符串索引 1-based）
    KEY = [b"encode32", b"decode32", b"encode64low", b"encode64high",
           b"decode64low", b"decode64high", b"HEAD_LENGTH",
           b"PACKAGE_MAX", b"MSG_FIRST_TOKEN_LEN",
           b"sendByteArr", b"receiveFunc", b"processFun"]
    kw_idx = {}
    for i, s in enumerate(strings):
        if s in KEY:
            kw_idx[s.decode()] = i + 1
    print("\n关键词字符串索引（1-based）:")
    for k, v in kw_idx.items():
        print("  %-22s = %d" % (k, v))

    # 在 ABC 数据中搜索这些索引的字节表示
    print("\n" + "=" * 72)
    print("在 ABC 字节码中搜索关键词引用")
    print("=" * 72)
    # 从字符串池末尾开始搜（方法体在后面）
    search_start = p
    for k, v in kw_idx.items():
        pat = enc_u30(v)
        hits = []
        i = search_start
        while i < len(d) - len(pat):
            j = d.find(pat, i)
            if j < 0:
                break
            hits.append(j)
            i = j + 1
            if len(hits) > 30:
                break
        print("  %-22s idx=%-6d 字节=%s  命中 %d 处"
              % (k, v, pat.hex(), len(hits)))
        for h in hits[:5]:
            ctx = d[max(0, h - 12):h + 12]
            print("      @%d: %s" % (h, ctx.hex()))

    # 打印一些关键 int 常量（可能是 HEAD_LENGTH 等）
    print("\n" + "=" * 72)
    print("前 100 个 int 常量")
    print("=" * 72)
    for k in range(0, min(len(ints), 100), 10):
        print("  [%3d] %s" % (k, ints[k:k + 10]))

    # 找特殊值
    print("\n" + "=" * 72)
    print("特殊 int 值")
    print("=" * 72)
    specials = {
        0xFFFFFF: "24位掩码",
        0xFFFFFFFF: "全1",
        0xFFFFFFF0: "低4位清零",
        0x0FFFFFFF: "高4位清零",
        0x7F: "7位掩码",
        0x80: "延续位",
        0x7FFFFFFF: "int最大值",
        0xFF: "字节全1",
        0xFFFF: "16位掩码",
    }
    for val, desc in specials.items():
        if val in ints:
            print("  0x%-10x (%d) : %s  → int[%d]"
                  % (val, val, desc, ints.index(val) + 1))
        else:
            print("  0x%-10x (%d) : %s  （未出现）" % (val, val, desc))


if __name__ == "__main__":
    main()
