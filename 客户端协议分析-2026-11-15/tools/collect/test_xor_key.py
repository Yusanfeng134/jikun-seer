# -*- coding: utf-8 -*-
"""验证：数据是否是 protobuf + XOR 加密。

protobuf wire type 只有 0-5 有效。
抓包中大量 0x66/0xe6 (wire type 6) → 非法 → 说明有 XOR。

观察：
  0x66 = 0110 0110   wire=6
  0xe6 = 1110 0110   wire=6
  0x8c = 1000 1100   wire=4
  0x06 = 0000 0110   wire=6
  0x26 = 0010 0110   wire=6
```

**所有高频字节的低 3 位都是 6 (110) 或 4 (100)。**

## 假设：XOR 密钥使 wire type 集中

如果原始 protobuf 的 wire type 分布是 {0,1,2,5}，
XOR 后变成 {6} 说明密钥低 3 位 = 6。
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
    print("总字节 %d" % len(allb))

    # 1) 低 3 位分布（wire type）
    print("\n" + "=" * 78)
    print("一、低 3 位分布（protobuf wire type）")
    print("=" * 78)
    c = Counter(b & 7 for b in allb)
    for k in sorted(c):
        print("  wire type %d (%s): %6d  %5.2f%%"
              % (k, format(k, "03b"), c[k], 100.0 * c[k] / len(allb)))

    # 2) 尝试各种 XOR 密钥，看哪个能让 wire type 合法
    print("\n" + "=" * 78)
    print("二、暴力搜索 XOR 密钥（使 wire type 全部 <= 5）")
    print("=" * 78)
    best = []
    for key in range(256):
        counts = Counter((b ^ key) & 7 for b in allb)
        illegal = sum(v for k, v in counts.items() if k > 5)
        pct = 100.0 * illegal / len(allb)
        best.append((pct, key))
    best.sort()
    print("  最优密钥（非法 wire type 占比最低）:")
    for pct, key in best[:10]:
        print("    key=0x%02x  非法占比 %.2f%%" % (key, pct))

    # 3) 用最优密钥解码
    print("\n" + "=" * 78)
    print("三、用最优密钥 0x%02x 解码" % best[0][1])
    print("=" * 78)
    key = best[0][1]
    for f in fs[:4]:
        dec = bytes(b ^ key for b in f)
        print("\n  原: %s" % f.hex())
        print("  解: %s" % dec.hex())
        print("  asc: %s" % "".join(
            chr(b) if 32 <= b < 127 else "." for b in dec))

    # 4) 检查是否单字节密钥足够
    print("\n" + "=" * 78)
    print("四、检查 0x03 帧（合法 wire type）")
    print("=" * 78)
    cnt = Counter(b & 7 for b in allb)
    w03 = [f for f in fs if f and (f[0] & 7) == 3]
    print("  首字节 wire type=3 的帧: %d" % len(w03))
    for f in w03[:5]:
        print("    %s" % f.hex())


if __name__ == "__main__":
    main()
