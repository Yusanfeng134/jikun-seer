# -*- coding: utf-8 -*-
"""解析 Flash SWF 的 ABC 字节码，提取双精度常量（协议号藏在这里）。

AS3 的协议号通常是 pushdouble / pushint 指令后的常量，
或在脚本常量池（cpool）的 doubles 表里。
"""
import os
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def read_u30(data, pos):
    """读 AS3 变长 32 位整数（最多 5 字节）。"""
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            return None, pos
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
        if shift > 35:
            return None, pos
    return result, pos


def scan_abc(body, label):
    """扫描整个 body 找 ABC 的常量池结构（doubles 表）。"""
    found = {}
    # ABC 常量池特征：以 u30 计数开头，然后 ints/strings/doubles
    # 这里用启发式：找连续的 8 字节 IEEE754 double，值在 40000-50000 之间
    for pos in range(0, len(body) - 8, 1):
        try:
            v = struct.unpack("<d", body[pos:pos + 8])[0]
        except struct.error:
            continue
        if 45000 <= v <= 46000 and v == int(v):
            iv = int(v)
            found[iv] = found.get(iv, 0) + 1
    if found:
        print("  %s: 命中 double 常量 %d 个" % (label, len(found)))
        top = sorted(found.items(), key=lambda x: -x[1])[:15]
        for k, n in top:
            print("     %d x%d" % (k, n))
    else:
        print("  %s: 无 45000-46000 区间 double" % label)
    return found


def main():
    for name in ("RobotCoreDLL_final.bin", "RobotAppDLL_final.bin"):
        p = os.path.join(FLASH, name)
        if not os.path.exists(p):
            continue
        body = open(p, "rb").read()
        print("=" * 66)
        print(name, "%.1f MB" % (len(body) / 1024 / 1024))
        scan_abc(body, name)
    return 0


if __name__ == "__main__":
    main()
