# -*- coding: utf-8 -*-
"""全量扫描 Flash 各 swf，找出含 DoABC（代码）的文件并提取协议常量。

AS3 SWF tag 编号：72(DoABC), 82 是别的。
多个文件可能是"加密 6 字节头 + zlib"，需先尝试解。
"""
import os
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def unwrap(data):
    """返回可能的 (标签, 解压后body) 列表。"""
    outs = []
    # 标准 swf
    if data[:3] in (b"FWS", b"CWS"):
        if data[:3] == b"CWS":
            try:
                outs.append(("CWS解压", zlib.decompress(data[8:])))
            except Exception:  # noqa: BLE001
                pass
        else:
            outs.append(("FWS", data[8:]))
    # 加密 6 字节头 + zlib
    idx = data.find(b"\x78\xda")
    if 0 <= idx <= 16:
        try:
            outs.append(("6字节头+zlib", zlib.decompress(data[idx:])))
        except Exception:  # noqa: BLE001
            pass
    return outs


def scan_tags(body, label):
    """返回 (tag 类型统计, DoABC 列表[(start,len)])。"""
    if len(body) < 16:
        return {}, []
    pos = 0
    nbits = body[0] >> 3
    pos += 1 + (nbits * 4 + 7) // 8 + 4
    codes = {}
    doabc = []
    while pos + 2 <= len(body):
        cl = struct.unpack("<H", body[pos:pos + 2])[0]
        pos += 2
        code = cl >> 6
        ln = cl & 0x3F
        if ln == 0x3F:
            if pos + 4 > len(body):
                break
            ln = struct.unpack("<I", body[pos:pos + 4])[0]
            pos += 4
        if code == 0:
            break
        codes[code] = codes.get(code, 0) + 1
        if code == 72:
            doabc.append((pos, ln))
        pos += ln
    return codes, doabc


def read_consts(body, start, length):
    """解析 ABC 常量池，返回 (ints, doubles)。"""
    p = start + 4  # skip flags
    def u30():
        nonlocal p
        r = 0
        s = 0
        while True:
            b = body[p]
            p += 1
            r |= (b & 0x7F) << s
            if not (b & 0x80):
                return r
            s += 7
    def s32():
        nonlocal p
        r = 0
        s = 0
        for _ in range(5):
            b = body[p]
            p += 1
            r |= (b & 0x7F) << s
            s += 7
            if not (b & 0x80):
                break
        if s < 32 and (r & (1 << (s - 1))):
            r -= 1 << s
        return r
    end = start + length
    p += 4  # minor + major
    ints = []
    try:
        n = u30()
        if not (0 <= n <= 500000):
            return [], []
        ints = [s32() for _ in range(max(0, n - 1))]
        nu = u30()
        if not (0 <= nu <= 500000):
            return ints, []
        for _ in range(max(0, nu - 1)):
            u30()
        nd = u30()
        if not (0 <= nd <= 200000):
            return ints, []
        dbl = []
        for _ in range(max(0, nd - 1)):
            if p + 8 > end:
                break
            dbl.append(struct.unpack("<d", body[p:p + 8])[0])
            p += 8
        return ints, dbl
    except Exception:  # noqa: BLE001
        return ints, []


def main():
    files = sorted(f for f in os.listdir(FLASH) if f.endswith(".swf"))
    for fn in files:
        p = os.path.join(FLASH, fn)
        data = open(p, "rb").read()
        print("=" * 66)
        print("%-26s %8.1f KB" % (fn, len(data) / 1024))
        found_any = False
        for label, body in unwrap(data):
            codes, doabc = scan_tags(body, label)
            if not codes:
                continue
            found_any = True
            print("  [%s] tag类型 top5: %s"
                  % (label, sorted(codes.items(), key=lambda x: -x[1])[:5]))
            print("       DoABC 块数: %d" % len(doabc))
            all_ints = []
            for st, ln in doabc:
                ints, dbl = read_consts(body, st, ln)
                all_ints.extend(ints)
            if all_ints:
                hit = sorted(set(v for v in all_ints if 45000 <= v < 46000))
                print("       int常量 %d 个；45xxx 区间: %s"
                      % (len(all_ints), hit[:25] if hit else "无"))
        if not found_any:
            print("  （无可用 tag 结构）")
    return 0


if __name__ == "__main__":
    main()
