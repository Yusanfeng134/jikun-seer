# -*- coding: utf-8 -*-
"""技能 ID 定位：用多局抓包交叉比对。

思路：
  不同局的精灵和技能不同，但战斗流程相似。
  找出「每局都出现、但值不同」的字段 → 这些就是技能/精灵相关的。
"""
import struct
import os
from collections import Counter, defaultdict

CAPS = [
    (r"C:\pktcap\flash_auto\cap_091845.bin", "第1局", "raw"),
    (r"C:\pktcap\flash_auto\cap_091526.bin", "第2局", "raw"),
    (r"C:\pktcap\flash_exp1\exp1_092614.bin", "第3局", "raw"),
    (r"C:\pktcap\flash_exp1\exp1_092525.bin", "第4局", "raw"),
    (r"C:\pktcap\flash_bi\final_093458.bin", "第5局(双向)", "bidi"),
]


def load_raw(path):
    """raw socket 格式：[2字节长度][IP包]"""
    d = open(path, "rb").read()
    pos = 0
    segs = []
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
        if len(tcp) > doff:
            segs.append(tcp[doff:])
    return segs


def load_bidi(path):
    """WinDivert 格式：[1字节方向][2字节长度][payload]"""
    d = open(path, "rb").read()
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
    return ups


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


def nibbles(f):
    """返回 [(type_tag, value)] 序列。"""
    return [(b & 0x0F, b >> 4) for b in f]


def main():
    datasets = {}
    for path, label, kind in CAPS:
        if not os.path.exists(path):
            print("跳过（不存在）: %s" % path)
            continue
        segs = load_raw(path) if kind == "raw" else load_bidi(path)
        fs = frames(segs)
        datasets[label] = fs
        print("%-12s 段=%3d 帧=%3d" % (label, len(segs), len(fs)))

    if not datasets:
        return

    print("\n" + "=" * 76)
    print("一、各局的帧类型分布（首字节）")
    print("=" * 76)
    print("  %-12s %s" % ("局", "  帧类型: 数量"))
    for label, fs in datasets.items():
        c = Counter(f[0] for f in fs if f)
        top = sorted(c.items(), key=lambda x: -x[1])[:6]
        s = "  ".join("%02x:%d" % (k, v) for k, v in top)
        print("  %-12s %s" % (label, s))

    print("\n" + "=" * 76)
    print("二、按帧长度分组（找结构一致的帧）")
    print("=" * 76)
    for label, fs in datasets.items():
        c = Counter(len(f) for f in fs)
        top = sorted(c.items(), key=lambda x: -x[1])[:8]
        print("  %-12s %s" % (label,
                               " ".join("L%d:%d" % (k, v) for k, v in top)))

    # 找最常见的帧长度
    print("\n" + "=" * 76)
    print("三、各局都有的帧长度 & 同长度帧的位域对比")
    print("=" * 76)
    common = None
    for label, fs in datasets.items():
        lens = set(len(f) for f in fs)
        common = lens if common is None else (common & lens)
    common = sorted(common or [])
    print("  共同帧长度: %s" % common[:12])

    for L in common[:6]:
        print("\n  ── 长度 %d ──" % L)
        for label, fs in datasets.items():
            sel = [f for f in fs if len(f) == L]
            if not sel:
                continue
            # 取该局这种帧的 prefix/频率
            c = Counter(sel)
            top, n = c.most_common(1)[0]
            print("    %-12s %2d 个, 最常见: %s (x%d)"
                  % (label, len(sel), top.hex(), n))

    # 关键：找 14 字节帧（心跳）在各局的差异
    print("\n" + "=" * 76)
    print("四、14 字节帧（心跳/主循环）逐局对比")
    print("=" * 76)
    for label, fs in datasets.items():
        sel = [f for f in fs if len(f) == 14 and f and f[0] == 0x9e]
        if not sel:
            continue
        print("\n  【%s】%d 个" % (label, len(sel)))
        # 统计偏移 1-3（会话ID）
        c = Counter(f[1:4].hex() for f in sel)
        print("    会话ID分布: %s"
              % ", ".join("%s x%d" % (k, v) for k, v in c.most_common(3)))
        # 位域统计
        for pos in range(4, 14):
            vals = Counter(f[pos] >> 4 for f in sel)
            tags = Counter(f[pos] & 0xF for f in sel)
            print("    偏移%2d: 高4位=%s  低4位=%s"
                  % (pos,
                     "/".join("%x" % k for k, _ in vals.most_common(4)),
                     "/".join("%x" % k for k, _ in tags.most_common(3))))


if __name__ == "__main__":
    main()
