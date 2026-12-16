# -*- coding: utf-8 -*-
"""按 SWF 规范解析 tag，找到所有 DoABC，再解析其 ABC 常量池。

SWF 结构：
  Header(8字节) + [FileAttributes] + [Metadata] ...
  每个 tag: (tagCodeAndLength u16) | if len==0x3F then u32 扩展长度
  ABC block 可能在 DoABC(82) tag 里。
  注意：本文件是"内层 SWF"（_final.bin 已经是完整的 CWS 解压体）。
"""
import os
import struct

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


class Reader:
    def __init__(self, d, p=0):
        self.d = d
        self.p = p

    def u8(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def u16(self):
        v = struct.unpack("<H", self.d[self.p:self.p + 2])[0]
        self.p += 2
        return v

    def u30(self):
        r = 0
        s = 0
        while True:
            b = self.d[self.p]
            self.p += 1
            r |= (b & 0x7F) << s
            if not (b & 0x80):
                return r
            s += 7

    def s32(self):
        r = 0
        s = 0
        for _ in range(5):
            b = self.d[self.p]
            self.p += 1
            r |= (b & 0x7F) << s
            s += 7
            if not (b & 0x80):
                break
        if s < 32 and (r & (1 << (s - 1))):
            r -= 1 << s
        return r


def parse_consts(data, start, end):
    """解析 [start,end) 内的 ABC 常量池，返回 (ints, doubles)。"""
    r = Reader(data, start)
    r.u16()
    r.u16()
    n = r.u30()
    if not (0 <= n <= 500000):
        return None, None
    ints = [r.s32() for _ in range(max(0, n - 1))]
    nu = r.u30()
    if not (0 <= nu <= 500000):
        return None, None
    for _ in range(max(0, nu - 1)):
        r.u30()
    nd = r.u30()
    if not (0 <= nd <= 200000):
        return None, None
    doubles = []
    for _ in range(max(0, nd - 1)):
        if r.p + 8 > end:
            break
        doubles.append(struct.unpack("<d", data[r.p:r.p + 8])[0])
        r.p += 8
    return ints, doubles


def main():
    for fn in ("RobotCoreDLL_dec.swf", "RobotAppDLL_dec.swf"):
        p = os.path.join(FLASH, fn)
        if not os.path.exists(p):
            continue
        data = open(p, "rb").read()
        print("=" * 66)
        print(fn, "%.1f MB  头: %s" % (len(data) / 1024 / 1024, data[:3]))
        # 跳过 SWF header
        if data[:3] == b"CWS":
            print("  这是压缩 SWF，需先解压")
            continue
        pos = 8
        # 跳过 RECT（位域）
        bits = data[pos]
        rect_bits = ((bits >> 3) & 0x1F) * 4
        pos += 1 + (rect_bits + 7) // 8
        pos += 4  # frameRate(2) + frameCount(2)

        all_ints = []
        all_doubles = []
        doabc = 0
        while pos + 2 <= len(data):
            code_len = struct.unpack("<H", data[pos:pos + 2])[0]
            pos += 2
            code = code_len >> 6
            ln = code_len & 0x3F
            if ln == 0x3F:
                if pos + 4 > len(data):
                    break
                ln = struct.unpack("<I", data[pos:pos + 4])[0]
                pos += 4
            if code == 0:
                break
            if code == 82:  # DoABC
                doabc += 1
                body_start = pos + 4  # 跳过 flags(u32)
                ints, dbls = parse_consts(data, body_start, pos + ln)
                if ints:
                    all_ints.extend(ints)
                if dbls:
                    all_doubles.extend(dbls)
            pos += ln
        print("  DoABC tag 数: %d" % doabc)
        print("  累计 int 常量: %d, double 常量: %d"
              % (len(all_ints), len(all_doubles)))
        for lo, hi, label in ((45000, 46000, "45xxx"), (19000, 20000, "19xxx")):
            hit = sorted(set(v for v in all_ints if lo <= v <= hi))
            print("  区间 %s: %s" % (label, hit[:30] if hit else "无"))
        hit2 = sorted(set(int(v) for v in all_doubles
                          if 45000 <= v <= 46000 and v == int(v)))
        print("  double 45xxx: %s" % (hit2[:20] if hit2 else "无"))
    return 0


if __name__ == "__main__":
    main()
