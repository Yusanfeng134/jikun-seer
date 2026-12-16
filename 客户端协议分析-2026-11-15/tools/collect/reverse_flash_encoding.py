# -*- coding: utf-8 -*-
"""结合真实帧 + 已知信息，反推 Flash 版的编码方式。

已知：
  - uid = 919067599 = 0x36C8F91F
  - 帧结构 = [4字节长度][body]
  - body 有大量重复片段 → 可能是简单异或或固定字典压缩
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_raw2\cap_090758.bin"


def frames():
    d = open(CAP, "rb").read()
    pos = 0
    stream = b""
    while pos + 2 <= len(d):
        ln = struct.unpack(">H", d[pos:pos + 2])[0]
        pos += 2
        if ln <= 0 or pos + ln > len(d):
            break
        pkt = d[pos:pos + ln]
        pos += ln
        if len(pkt) < 20:
            continue
        ihl = (pkt[0] & 0x0F) * 4
        if pkt[9] != 6 or len(pkt) < ihl + 20:
            continue
        tcp = pkt[ihl:]
        doff = (tcp[12] >> 4) * 4
        stream += tcp[doff:]
    # 切帧
    out = []
    i = 0
    while i + 4 <= len(stream):
        ln = struct.unpack(">I", stream[i:i + 4])[0]
        if ln < 4 or ln > 5000 or i + ln > len(stream):
            i += 1
            continue
        out.append(stream[i + 4:i + ln])
        i += ln
    return out


def main():
    fs = frames()
    print("帧数:", len(fs))

    uid = 919067599
    print("uid = %d = 0x%08X" % (uid, uid))

    # 1. 找 uid 是否以各种编码出现
    print("\n=== 搜索 uid 的出现 ===")
    pats = {
        "BE32": struct.pack(">I", uid),
        "LE32": struct.pack("<I", uid),
        "BE64": struct.pack(">Q", uid),
        "LE64": struct.pack("<Q", uid),
        "ASCII": str(uid).encode(),
    }
    allbody = b"".join(fs)
    for name, p in pats.items():
        n = allbody.count(p)
        print("  %-6s %s : %d 次" % (name, p.hex(), n))

    # 2. 统计所有 2 字节、3 字节片段的频率（找压缩字典）
    print("\n=== 高频 3 字节片段 ===")
    c3 = Counter()
    for f in fs:
        for i in range(len(f) - 2):
            c3[f[i:i + 3]] += 1
    for k, n in c3.most_common(20):
        print("  %s x%d" % (k.hex(), n))

    print("\n=== 高频 4 字节片段 ===")
    c4 = Counter()
    for f in fs:
        for i in range(len(f) - 3):
            c4[f[i:i + 4]] += 1
    for k, n in c4.most_common(20):
        print("  %s x%d" % (k.hex(), n))

    # 3. 尝试：假设是 protobuf，看第一个字节的 key 分布
    print("\n=== 每个帧 body 首字节 ===")
    for i, f in enumerate(fs[:20], 1):
        b0 = f[0]
        print("  帧%-2d  首字节=0x%02x  field=%d wiretype=%d"
              % (i, b0, b0 >> 3, b0 & 7))

    # 4. 尝试异或：如果 body 是 protobuf，首字节通常是 0x08/0x0a/0x12...
    #    统计首字节和常见 protobuf key 的异或值
    print("\n=== 首字节 vs 常见 protobuf key 的 XOR ===")
    common_keys = [0x08, 0x0a, 0x10, 0x12, 0x18, 0x1a, 0x20, 0x22,
                   0x28, 0x2a, 0x30, 0x32, 0x38, 0x3a, 0x40, 0x42]
    xors = Counter()
    for f in fs:
        for k in common_keys:
            xors[f[0] ^ k] += 1
    for x, n in xors.most_common(10):
        print("  XOR=0x%02x 出现 %d 次" % (x, n))


if __name__ == "__main__":
    main()
