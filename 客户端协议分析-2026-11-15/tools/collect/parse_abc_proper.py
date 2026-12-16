# -*- coding: utf-8 -*-
"""从定位到的 ABC 块解析 AS3 常量池，提取协议号与类名。

已定位：RobotCoreDLL_dec.swf 的 ABC 代码块在 offset 33542232 附近
（版本签名 16,46 => 0x10 0x00 0x2e 0x00）
"""
import os
import struct

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
ABC_HINT = 33542232


class R:
    def __init__(self, d, p):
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

    def s32(self):
        v, self.p = struct.unpack("<i", self.d[self.p:self.p + 4])[0], self.p + 4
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

    def s32v(self):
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

    def doubles(self):
        v = struct.unpack("<d", self.d[self.p:self.p + 8])[0]
        self.p += 8
        return v


def parse_abc(data, start):
    r = R(data, start)
    minor = r.u16()
    major = r.u16()
    print("  ABC 版本: %d.%d" % (major, minor))
    n = r.u30()
    ints = []
    if n:
        for _ in range(n - 1):
            ints.append(r.s32v())
    nu = r.u30()
    uints = []
    if nu:
        for _ in range(nu - 1):
            uints.append(r.u30())
    nd = r.u30()
    dbls = []
    if nd:
        for _ in range(nd - 1):
            dbls.append(r.doubles())
    ns = r.u30()
    strs = []
    if ns:
        for _ in range(ns - 1):
            ln = r.u30()
            s = data[r.p:r.p + ln]
            r.p += ln
            strs.append(s)
    print("  常量池: int=%d uint=%d double=%d string=%d"
          % (len(ints), len(uints), len(dbls), len(strs)))
    return ints, uints, dbls, strs


def main():
    for fn in ("RobotCoreDLL_dec.swf", "RobotAppDLL_dec.swf"):
        p = os.path.join(FLASH, fn)
        data = open(p, "rb").read()
        print("=" * 66)
        print(fn, "%.1f MB" % (len(data) / 1024 / 1024))
        # 找 (16,46) 版本签名
        hits = []
        idx = 0
        while True:
            i = data.find(b"\x10\x00\x2e\x00", idx)
            if i < 0:
                break
            hits.append(i)
            idx = i + 1
        print("  候选 ABC 起点(版本签名处-4):", [h - 4 for h in hits])
        for h in hits:
            start = h - 4
            print("  -- 尝试 @%d --" % start)
            try:
                ints, uints, dbls, strs = parse_abc(data, start)
            except Exception as e:  # noqa: BLE001
                print("     解析失败:", e)
                continue
            # 协议号扫描
            for lo, hi, label in ((45000, 46000, "45xxx协议号"),
                                  (19000, 20000, "19xxx")):
                h2 = sorted(set(v for v in ints if lo <= v < hi))
                if h2:
                    print("     %s: %s" % (label, h2[:30]))
                else:
                    print("     %s: 无" % label)
            # 类名
            cls = [s for s in strs if b"PeakJihad" in s]
            print("     含 PeakJihad 的字符串 %d 个: %s"
                  % (len(cls), [c.decode("utf-8", "ignore") for c in cls[:8]]))
    return 0


if __name__ == "__main__":
    main()
