# -*- coding: utf-8 -*-
"""从 Flash AS3 代码中提取 encode32/decode32 的实现线索。

AS3 字节码中，函数名和常量会连续存储。找到函数名后，
周边会有它用到的常量（如 0x7F, 0x80, 移位值等）。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        import zlib
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d[8:]
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        import zlib
        return zlib.decompress(d[i:])
    return d


def main():
    body = load("RobotCoreDLL_dec.swf")
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")
    print("代码大小: %.1f MB" % (len(body) / 1024 / 1024))

    print("=" * 76)
    print("一、encode/decode 相关标识符")
    print("=" * 76)
    ids = sorted(set(re.findall(
        r"[A-Za-z_][A-Za-z0-9_]*(?:encode|decode|Encode|Decode)[A-Za-z0-9_]*",
        txt)))
    for i in ids[:40]:
        print("  ", i)

    print("\n" + "=" * 76)
    print("二、encode32 邻域（找实现常量）")
    print("=" * 76)
    for kw in ("encode32", "decode32", "encode64low", "encode64high"):
        idx = txt.find(kw)
        if idx < 0:
            continue
        s = max(0, idx - 600)
        e = min(len(txt), idx + 900)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("\n[%s] @%d" % (kw, idx))
        print("  ", seg[:1200])

    print("\n" + "=" * 76)
    print("三、PACKAGE_MAX / HEAD_LENGTH / MSG_FIRST_TOKEN_LEN 邻域")
    print("=" * 76)
    for kw in ("PACKAGE_MAX", "HEAD_LENGTH", "MSG_FIRST_TOKEN_LEN"):
        idx = txt.find(kw)
        if idx < 0:
            continue
        s = max(0, idx - 400)
        e = min(len(txt), idx + 700)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("\n[%s]" % kw)
        print("  ", seg[:900])

    print("\n" + "=" * 76)
    print("四、SocketHelper / sendByteArr 邻域")
    print("=" * 76)
    for kw in ("sendByteArr", "receiveFunc", "processFun"):
        idx = txt.find(kw)
        if idx < 0:
            continue
        s = max(0, idx - 800)
        e = min(len(txt), idx + 1200)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("\n[%s]" % kw)
        print("  ", seg[:1400])

    return 0


if __name__ == "__main__":
    main()
