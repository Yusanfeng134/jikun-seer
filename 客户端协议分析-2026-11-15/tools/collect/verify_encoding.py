# -*- coding: utf-8 -*-
"""用抓包数据验证编码公式。

已确认的算法（从 ABC @1581454 反汇编）：
  对于每个 16 位整数 v:
    byte1 = (v & 0x01F0) >> 4
    byte2 = v & 0x0F

但 0x01F0 只覆盖 bit4-8，说明这可能只处理部分数据。

验证思路：
  1. 抓包中的所有字节，高4位和低4位分别统计
  2. 如果 byte1 的值域是 0x00-0x1F，byte2 是 0x00-0x0F，符合公式
  3. 检查相邻字节对是否满足 (b1 << 4 | b2) 的规律
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"


def load():
    d = open(CAP, "rb").read()
    pos = 0
    ups = []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        if di == 1:
            ups.append(d[pos:pos + ln])
        pos += ln
    fs = []
    for seg in ups:
        i = 0
        while i + 4 <= len(seg):
            fl = struct.unpack(">I", seg[i:i + 4])[0]
            if 4 <= fl and i + fl <= len(seg):
                fs.append(seg[i + 4:i + fl])
                i += fl
            else:
                break
    return fs


def main():
    fs = load()
    allb = b"".join(fs)
    print("总帧 %d, 总字节 %d" % (len(fs), len(allb)))

    # 1) 高4位分布（如果 byte1 来自 (v & 0x1F0) >> 4，高4位应 <= 0x1F 即 0或1）
    print("\n" + "=" * 78)
    print("一、所有字节的高4位分布")
    print("=" * 78)
    hi = Counter(b >> 4 for b in allb)
    for k in sorted(hi):
        pct = 100.0 * hi[k] / len(allb)
        print("  高4位 0x%x (%s): %6d  %5.2f%%"
              % (k, format(k, "04b"), hi[k], pct))

    # 2) 低4位分布
    print("\n" + "=" * 78)
    print("二、所有字节的低4位分布")
    print("=" * 78)
    lo = Counter(b & 0xF for b in allb)
    for k in sorted(lo):
        pct = 100.0 * lo[k] / len(allb)
        print("  低4位 0x%x (%s): %6d  %5.2f%%"
              % (k, format(k, "04b"), lo[k], pct))

    # 3) 验证：相邻字节对 (hi[i], lo[i+1]) 是否能组成 16 位值
    print("\n" + "=" * 78)
    print("三、尝试：每字节的高4位是数据，低4位是标记")
    print("=" * 78)
    # 取一个已知帧分析
    for f in fs[:3]:
        print("\n  帧 len=%d: %s" % (len(f), f.hex()))
        print("    (高,低) 对:")
        pairs = [(b >> 4, b & 0xF) for b in f]
        print("    %s" % " ".join("%x/%x" % p for p in pairs))

    # 4) 关键：如果算法是 (v & 0x1F0)>>4 和 v & 0x0F
    #    那么 byte1 只取 v 的 bit4-8，byte2 取 bit0-3
    #    v 的 bit9-15 丢失了！
    #    这说明「0x1F0」可能是错的，实际是 0xFF0 或 0xFFFF
    print("\n" + "=" * 78)
    print("四、重新推演：可能的正确掩码")
    print("=" * 78)
    masks = {
        "0x01F0": 0x01F0,   # 反汇编显示 496
        "0x0FF0": 0x0FF0,   # 假设是笔误/显示问题
        "0xFFF0": 0xFFF0,
        "0x001F": 0x001F,
    }
    for name, m in masks.items():
        # 验证：如果 v 的字节是 [hi][lo]，那 (v&m)>>4 和 v&0xF 能否还原？
        print("  掩码 %s:" % name)
        # 取真实数据验证
        f = fs[0]
        v = struct.unpack(">H", f[4:6])[0]
        b1 = (v & m) >> 4
        b2 = v & 0xF
        print("    v=0x%04x -> b1=0x%02x b2=0x%02x  原始字节=%02x %02x"
              % (v, b1, b2, f[4], f[5]))

    # 5) 关键验证：抓包中的 9e bd b5 8c 是否能用公式生成
    print("\n" + "=" * 78)
    print("五、验证会话魔数 9ebdb58c")
    print("=" * 78)
    sess = bytes.fromhex("9ebdb58c")
    print("  会话: %s" % sess.hex())
    for b in sess:
        print("    0x%02x -> 高4位 0x%x, 低4位 0x%x" % (b, b >> 4, b & 0xF))

    # 6) 假设：16 位值 v 编码成 2 字节，公式是
    #    b1 = (v >> 4) & 0xFF
    #    b2 = v & 0x0F | (某标记 << 4)
    print("\n" + "=" * 78)
    print("六、尝试：b1=(v>>4)&0xFF, b2=(v&0xF)|(tag<<4)")
    print("=" * 78)
    for f in fs[:5]:
        print("\n  帧: %s" % f.hex())
        for i in range(0, len(f) - 1, 2):
            b1, b2 = f[i], f[i + 1]
            v = ((b1 & 0xFF) << 4) | (b2 & 0xF)
            tag = b2 >> 4
            print("    (%02x,%02x) -> v=0x%03x tag=0x%x" % (b1, b2, v, tag))


if __name__ == "__main__":
    main()
