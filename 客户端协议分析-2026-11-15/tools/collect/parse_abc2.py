# -*- coding: utf-8 -*-
"""正确解析 SWF 标签，找到 DoABC 并解析 ABC 常量池。"""
import struct
import os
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


def iter_tags(d):
    """遍历 SWF 标签，yield (code, pos, length)。"""
    nbits = d[8] >> 3
    rectbytes = (5 + nbits * 4 + 7) // 8
    pos = 8 + rectbytes + 4     # RECT + frameRate(2) + frameCount(2)
    while pos + 2 <= len(d):
        v = struct.unpack("<H", d[pos:pos + 2])[0]
        code = v >> 6
        length = v & 0x3F
        p = pos + 2
        if length == 0x3F:
            if p + 4 > len(d):
                break
            length = struct.unpack("<I", d[p:p + 4])[0]
            p += 4
        yield code, p, length
        pos = p + length
        if code == 0:           # End
            break


def read_u30(buf, pos):
    v = 0
    for i in range(5):
        b = buf[pos + i]
        v |= (b & 0x7F) << (7 * i)
        if not (b & 0x80):
            return v, pos + i + 1
    return v, pos + 5


def parse_abc_strings_and_ints(buf, start, length):
    end = start + length
    p = start + 4          # flags
    p += 4                 # minor, major

    def count():
        nonlocal p
        n, p = read_u30(buf, p)
        return n

    n_int = count()
    ints = []
    for _ in range(max(0, n_int - 1)):
        if p >= end:
            break
        v, p = read_u30(buf, p)
        ints.append(v)

    n_uint = count()
    uints = []
    for _ in range(max(0, n_uint - 1)):
        if p >= end:
            break
        v, p = read_u30(buf, p)
        uints.append(v)

    n_dbl = count()
    doubles = []
    for _ in range(max(0, n_dbl - 1)):
        if p + 8 > end:
            break
        doubles.append(struct.unpack("<d", buf[p:p + 8])[0])
        p += 8

    n_str = count()
    strings = []
    for _ in range(max(0, n_str - 1)):
        if p >= end:
            break
        ln, p = read_u30(buf, p)
        strings.append(buf[p:p + ln])
        p += ln
    return ints, uints, doubles, strings


def main():
    body = load("RobotCoreDLL_dec.swf")
    print("文件大小: %.1f MB" % (len(body) / 1024 / 1024))

    abc_tags = []
    tagcount = 0
    for code, p, ln in iter_tags(body):
        tagcount += 1
        if code == 82:
            abc_tags.append((p, ln))
    print("标签总数: %d, DoABC 标签: %d" % (tagcount, len(abc_tags)))

    keywords = {b"encode32", b"decode32", b"HEAD_LENGTH", b"PACKAGE_MAX",
                b"MSG_FIRST_TOKEN_LEN", b"SocketHelper", b"sendByteArr",
                b"decode64low", b"decode64high"}

    for idx, (st, ln) in enumerate(abc_tags):
        try:
            ints, uints, doubles, strings = parse_abc_strings_and_ints(
                body, st, ln)
        except Exception as e:  # noqa: BLE001
            print("  [%d] 解析异常: %s" % (idx, e))
            continue
        hits = [s for s in strings if s in keywords]
        print("\n" + "=" * 72)
        print("DoABC[%d] @%d len=%d" % (idx, st, ln))
        print("  ints=%d uints=%d doubles=%d strings=%d"
              % (len(ints), len(uints), len(doubles), len(strings)))
        if hits:
            print("  ★ 命中关键词: %s"
                  % [h.decode("ascii", "replace") for h in hits])
            print("\n  --- int 常量（前 100）---")
            for k in range(0, min(len(ints), 100), 10):
                print("   ", ints[k:k + 10])
            print("\n  --- uint 常量（前 100）---")
            for k in range(0, min(len(uints), 100), 10):
                print("   ", uints[k:k + 10])
            print("\n  --- double 常量（前 60）---")
            for k in range(0, min(len(doubles), 60), 10):
                print("   ", ["%.6g" % x for x in doubles[k:k + 10]])


if __name__ == "__main__":
    main()
