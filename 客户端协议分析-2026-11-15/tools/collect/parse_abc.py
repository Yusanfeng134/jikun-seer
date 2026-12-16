# -*- coding: utf-8 -*-
"""正确解析 SWF ABC 字节码结构，提取所有常量池的整数。

AS3 常量池结构（每个 ABC block）：
  minor(16) major(16)
  int_count(u30) [int_count-1]*s32      ← 变长编码
  uint_count(u30) [uint_count-1]*u32
  double_count(u30) [..]*8byte
  string_count(u30) [..]*字符串
  ...然后才是 body
协议号 45137 等通常在 int 常量池里。
"""
import os
import struct

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
RANGES = [(45000, 46000), (19000, 20000), (2500, 2600)]


class Reader:
    def __init__(self, data, pos=0):
        self.d = data
        self.p = pos

    def u8(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def u16(self):
        v = struct.unpack("<H", self.d[self.p:self.p + 2])[0]
        self.p += 2
        return v

    def u30(self):
        result = 0
        shift = 0
        while True:
            b = self.d[self.p]
            self.p += 1
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                return result
            shift += 7

    def s32(self):
        """有符号变长编码（最多 5 字节）。"""
        result = 0
        shift = 0
        for _ in range(5):
            b = self.d[self.p]
            self.p += 1
            result |= (b & 0x7F) << shift
            shift += 7
            if not (b & 0x80):
                break
        if shift < 32 and (result & (1 << (shift - 1))):
            result |= -(1 << shift)
        return result

    def skip_string(self):
        n = self.u30()
        self.p += n

    def skip_bytes(self, n):
        self.p += n


def try_parse_abc(data, start):
    """从 start 位置尝试解析一个 ABC 常量池，返回 int 列表或 None。"""
    try:
        r = Reader(data, start)
        r.u16()   # minor
        r.u16()   # major
        n_int = r.u30()
        if not (0 <= n_int <= 200000):
            return None
        ints = []
        for _ in range(max(0, n_int - 1)):
            ints.append(r.s32())
        n_uint = r.u30()
        if not (0 <= n_uint <= 200000):
            return None
        for _ in range(max(0, n_uint - 1)):
            r.u30()
        n_dbl = r.u30()
        if not (0 <= n_dbl <= 100000):
            return None
        r.skip_bytes(8 * max(0, n_dbl - 1))
        n_str = r.u30()
        if not (0 <= n_str <= 300000):
            return None
        for _ in range(max(0, n_str - 1)):
            r.skip_string()
        return ints
    except Exception:  # noqa: BLE001
        return None


def main():
    for name in ("RobotCoreDLL_final.bin", "RobotAppDLL_final.bin"):
        p = os.path.join(FLASH, name)
        if not os.path.exists(p):
            continue
        data = open(p, "rb").read()
        print("=" * 66)
        print(name, "%.1f MB" % (len(data) / 1024 / 1024))
        found_all = {}
        ok_blocks = 0
        # ABC block 以 DoABC tag 出现；用扫描方式找合理的常量池头
        for start in range(0, len(data) - 64, 1):
            ints = try_parse_abc(data, start)
            if not ints:
                continue
            if len(ints) < 20:
                continue
            ok_blocks += 1
            for v in ints:
                for lo, hi in RANGES:
                    if lo <= v <= hi:
                        found_all.setdefault(v, 0)
                        found_all[v] += 1
                        break
            if ok_blocks >= 200:
                break
        print("  解析成功的 ABC 常量池: %d" % ok_blocks)
        if found_all:
            print("  命中目标区间常量 %d 个：" % len(found_all))
            for k in sorted(found_all)[:40]:
                print("     %d x%d" % (k, found_all[k]))
        else:
            print("  无命中")
    return 0


if __name__ == "__main__":
    main()
