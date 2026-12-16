# -*- coding: utf-8 -*-
"""搜索 SocketEncryptImplNew 的实际加密算法。

关键线索：
  - 字段: _headInfo / _packageLen / _sendBodyLen / _dataLen
  - 方法: packHead / pack / parseData / onData
  - ZigZag 编码

观察到的 6 字节头（从抓包）：9ebdb58c + 2字节
观察到的编码：[高4位数据][低4位标记]

搜索：方法体里同时出现的 pushbyte 4/6/8/0xf + bitand/shift
"""
import struct
import zlib
import os
from collections import Counter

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


def get_abc(name="RobotCoreDLL_dec.swf"):
    body = load(name)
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
    print("ABC: %d 字节" % len(abc))

    # 方法体区（池后）
    start = 439407
    region = abc[start:]

    # 特征1: pushbyte 后面跟位运算
    print("=" * 78)
    print("一、搜索位操作特征")
    print("=" * 78)
    pats = {
        "pushbyte4 + bitand": bytes([0x24, 0x04, 0xa8]),
        "pushbyte8 + bitand": bytes([0x24, 0x08, 0xa8]),
        "pushbyte6 + bitand": bytes([0x24, 0x06, 0xa8]),
        "pushbyte15 + bitand": bytes([0x24, 0x0f, 0xa8]),
        "bitand + pushbyte4": bytes([0xa8, 0x24, 0x04]),
        "bitand + pushbyte8": bytes([0xa8, 0x24, 0x08]),
        "bitand + pushbyte0f": bytes([0xa8, 0x24, 0x0f]),
        "pushbyte4 + lshift": bytes([0x24, 0x04, 0xa5]),
        "pushbyte4 + rshift": bytes([0x24, 0x04, 0xa6]),
        "pushbyte4 + urshift": bytes([0x24, 0x04, 0xa7]),
        "lshift + pushbyte4": bytes([0xa5, 0x24, 0x04]),
        "rshift + pushbyte4": bytes([0xa6, 0x24, 0x04]),
    }
    for name, pat in pats.items():
        hits = []
        i = 0
        while True:
            j = region.find(pat, i)
            if j < 0 or len(hits) > 20:
                break
            hits.append(j + start)
            i = j + 1
        if hits:
            print("  %-24s %d 处: %s" % (name, len(hits), hits[:8]))

    # 特征2: 找包含多个位运算的密集区
    print("\n" + "=" * 78)
    print("二、位运算密集区（窗口 48 字节，>=8 次位运算）")
    print("=" * 78)
    bitops = {0xa5, 0xa6, 0xa7, 0xa8, 0xa9, 0xaa}
    for win in (48,):
        found = []
        for i in range(0, len(region) - win, 8):
            chunk = region[i:i + win]
            n = sum(1 for b in chunk if b in bitops)
            if n >= 8:
                found.append((n, i + start))
        found.sort(reverse=True)
        for n, off in found[:8]:
            seg = abc[off - 32:off + 80]
            print("\n  @%d  位运算 %d 次" % (off, n))
            print("    %s" % seg.hex())

    # 特征3: 找 ZigZag 相关代码
    print("\n" + "=" * 78)
    print("三、ZigZag 定义与使用")
    print("=" * 78)
    # ZigZag 编码: (n << 1) ^ (n >> 31)
    # 指令: pushbyte 1, lshift, pushbyte 31, rshift, bitxor
    seqs = {
        "zigzag_enc": bytes([0x24, 0x01, 0xa5, 0x24, 0x1f, 0xa6, 0xaa]),
        "zigzag_dec": bytes([0xa6, 0x24, 0x01, 0xa8, 0xaa]),
        "pushbyte31": bytes([0x24, 0x1f]),
        "pushbyte1_lshift": bytes([0x24, 0x01, 0xa5]),
    }
    for name, pat in seqs.items():
        hits = []
        i = 0
        while True:
            j = region.find(pat, i)
            if j < 0 or len(hits) > 12:
                break
            hits.append(j + start)
            i = j + 1
        print("  %-20s %d 处: %s" % (name, len(hits), hits[:6]))


if __name__ == "__main__":
    main()
