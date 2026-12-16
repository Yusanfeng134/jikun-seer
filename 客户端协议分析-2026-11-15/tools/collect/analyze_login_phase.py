# -*- coding: utf-8 -*-
"""分析登录阶段的抓包：连接建立 → 进入游戏 → 进入3v3。

关键：连接刚建立时的前 N 帧包含完整的登录握手。
"""
import struct
import os
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load():
    d = open(CAP, "rb").read()
    pos = 0
    ups, downs = [], []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        if di == 1:
            ups.append(d[pos:pos + ln])
        else:
            downs.append(d[pos:pos + ln])
        pos += ln
    return ups, downs


def frames(segs):
    out = []
    for p in segs:
        i = 0
        while i + 4 <= len(p):
            fl = struct.unpack(">I", p[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(p):
                out.append(p[i + 4:i + fl])
                i += fl
            else:
                break
    return out


def main():
    ups, downs = load()
    print("上行段 %d, 下行段 %d" % (len(ups), len(downs)))

    # 关键：连接是长时间建立的，抓包开始时已经连上
    # 我们要找的是「开始时」的帧
    print("\n" + "=" * 78)
    print("一、抓包开始时的前 20 个上行段（可能是登录/进场景）")
    print("=" * 78)
    for i, p in enumerate(ups[:20], 1):
        print("  [%2d] len=%3d  %s" % (i, len(p), p[:40].hex()))

    print("\n" + "=" * 78)
    print("二、前 20 个下行段")
    print("=" * 78)
    for i, p in enumerate(downs[:12], 1):
        print("  [%2d] len=%4d  %s" % (i, len(p), p[:40].hex()))

    # 上行首帧
    uf = frames(ups)
    df = frames(downs)
    print("\n" + "=" * 78)
    print("三、上行帧序列（前 40）")
    print("=" * 78)
    for i, f in enumerate(uf[:40], 1):
        print("  %2d. len=%-3d cmd=0x%02x  %s"
              % (i, len(f), f[0], f[:32].hex()))

    print("\n" + "=" * 78)
    print("四、下行帧序列（前 20）")
    print("=" * 78)
    for i, f in enumerate(df[:20], 1):
        print("  %2d. len=%-4d cmd=0x%02x  %s"
              % (i, len(f), f[0], f[:32].hex()))

    # 找「只出现一次」的帧（登录/初始化）
    print("\n" + "=" * 78)
    print("五、上行中只出现一次的帧（可能是初始化/登录）")
    print("=" * 78)
    c = Counter(f for f in uf)
    once = [f for f, n in c.items() if n == 1]
    print("  单次出现的帧: %d 个" % len(once))
    for f in once[:15]:
        print("    len=%-3d %s" % (len(f), f.hex()))

    # 大帧
    print("\n" + "=" * 78)
    print("六、上行大帧（>60 字节，可能是登录/状态同步）")
    print("=" * 78)
    for f in sorted(uf, key=lambda x: -len(x))[:10]:
        print("  len=%-4d %s" % (len(f), f[:60].hex()))

    # 下行大帧
    print("\n" + "=" * 78)
    print("七、下行大帧（可能是服务器初始数据）")
    print("=" * 78)
    for f in sorted(df, key=lambda x: -len(x))[:6]:
        print("  len=%-4d %s" % (len(f), f[:60].hex()))


if __name__ == "__main__":
    main()
