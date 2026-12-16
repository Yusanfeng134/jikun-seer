# -*- coding: utf-8 -*-
"""完整帧切分：正确识别多帧打包。

关键：每个 TCP 段可能包含多个 `[长度4][body]` 帧。
之前的切分是对的，但要保留「段序号」以便理解时序。
"""
import struct
from collections import Counter, OrderedDict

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
    return ups


def split_frames(seg):
    """一个 TCP 段可能含多个帧。"""
    out = []
    i = 0
    while i + 4 <= len(seg):
        fl = struct.unpack(">I", seg[i:i + 4])[0]
        if 4 <= fl and i + fl <= len(seg):
            out.append(seg[i + 4:i + fl])
            i += fl
        else:
            break
    return out


def main():
    ups = load()
    print("上行段: %d" % len(ups))

    allf = []
    for seg in ups:
        for f in split_frames(seg):
            allf.append(f)
    print("总帧: %d" % len(allf))

    # 1) 帧内是否还有 a3e066（可能是子结构）
    print("\n" + "=" * 78)
    print("一、帧内 a3e066 的位置")
    print("=" * 78)
    posc = Counter()
    for f in allf:
        idx = f.find(b"\xa3\xe0\x66")
        if idx >= 0:
            posc[idx] += 1
    print("  含 a3e066 的帧: %d / %d" % (sum(posc.values()), len(allf)))
    for k, v in posc.most_common(12):
        print("    偏移 %2d : %d 帧" % (k, v))

    # 2) 按帧长度分组，找结构
    print("\n" + "=" * 78)
    print("二、按帧长度分组（前 10 种）")
    print("=" * 78)
    by_len = OrderedDict()
    for f in allf:
        by_len.setdefault(len(f), []).append(f)
    for ln in sorted(by_len, key=lambda x: -len(by_len[x]))[:10]:
        group = by_len[ln]
        print("\n  长度 %-3d : %d 帧" % (ln, len(group)))
        # 逐偏移找恒定/变化
        const_parts = []
        var_parts = []
        for pos in range(ln):
            vals = set(f[pos] for f in group)
            if len(vals) == 1:
                const_parts.append((pos, list(vals)[0]))
            else:
                var_parts.append((pos, len(vals)))
        if const_parts:
            print("    恒定: %s"
                  % " ".join("%d:%02x" % (p, v) for p, v in const_parts[:20]))
        if var_parts:
            print("    变化: %s"
                  % " ".join("%d(%d种)" % (p, n) for p, n in var_parts[:20]))

    # 3) 状态机：看帧类型序列是否呈现阶段性
    print("\n" + "=" * 78)
    print("三、帧序列按长度分阶段")
    print("=" * 78)
    seq = []
    for i, f in enumerate(allf):
        seq.append("%d:%d" % (len(f), f[0]))
    for k in range(0, min(len(seq), 100), 10):
        print("  " + "  ".join(seq[k:k + 10]))

    # 4) 找「首次出现」的帧 → 这些是初始化/登录帧
    print("\n" + "=" * 78)
    print("四、各帧类型的首次出现位置")
    print("=" * 78)
    first = {}
    for i, f in enumerate(allf):
        key = (len(f), f[0])
        if key not in first:
            first[key] = i
    for key in sorted(first, key=lambda k: first[k]):
        print("  第 %3d 帧: len=%-3d cmd=0x%02x" % (first[key], key[0], key[1]))


if __name__ == "__main__":
    main()
