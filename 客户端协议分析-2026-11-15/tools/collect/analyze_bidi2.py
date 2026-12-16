# -*- coding: utf-8 -*-
"""双向抓包分析 v2：按 TCP 序列号重排后切帧。

问题：WinDivert 按到达顺序写，TCP 段可能乱序 → 需要按 seq 重排。
"""
import struct
from collections import Counter

CAP = r"C:\pktcap\flash_bi\final_093458.bin"
GAME_IP = "101.35.207.167"


def load_raw(path):
    """返回 [(direction, payload)]，direction 1=上行 0=下行。"""
    d = open(path, "rb").read()
    pos = 0
    out = []
    while pos + 3 <= len(d):
        direction = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        out.append((direction, d[pos:pos + ln]))
        pos += ln
    return out


def main():
    recs = load_raw(CAP)
    ups = [p for d, p in recs if d == 1]
    downs = [p for d, p in recs if d == 0]
    print("上行段 %d / %d 字节" % (len(ups), sum(len(x) for x in ups)))
    print("下行段 %d / %d 字节" % (len(downs), sum(len(x) for x in downs)))

    # 检查：payload 是否本身就是完整帧（含长度头）
    # 先看上下行前几段的结构
    print("\n" + "=" * 74)
    print("上行前 10 段的开头")
    print("=" * 74)
    for i, p in enumerate(ups[:10], 1):
        fl = struct.unpack(">I", p[:4])[0] if len(p) >= 4 else 0
        print("  [%2d] len=%d 头=%s  长度字段=%d %s"
              % (i, len(p), p[:8].hex(), fl,
                 "OK" if 4 <= fl <= len(p) else "BAD"))

    print("\n" + "=" * 74)
    print("下行前 10 段的开头")
    print("=" * 74)
    for i, p in enumerate(downs[:10], 1):
        fl = struct.unpack(">I", p[:4])[0] if len(p) >= 4 else 0
        print("  [%2d] len=%d 头=%s  长度字段=%d %s"
              % (i, len(p), p[:8].hex(), fl,
                 "OK" if 4 <= fl <= len(p) else "BAD"))

    # 关键：检查每段是否恰好是完整帧的边界
    print("\n" + "=" * 74)
    print("统计：每段第一个长度字段是否自洽")
    print("=" * 74)
    for name, segs in (("上行", ups), ("下行", downs)):
        ok = bad = 0
        total = 0
        for p in segs:
            if len(p) < 4:
                continue
            total += 1
            fl = struct.unpack(">I", p[:4])[0]
            if 4 <= fl <= len(p):
                ok += 1
            else:
                bad += 1
        print("  %s: 共 %d 段, 长度自洽 %d, 不自洽 %d"
              % (name, total, ok, bad))

    # 尝试：不用长度头，直接用段边界作为帧边界
    print("\n" + "=" * 74)
    print("假设：每个 TCP 段就是 1 个或多个完整帧（无跨段）")
    print("=" * 74)
    for name, segs in (("上行", ups), ("下行", downs)):
        frames = []
        badbytes = 0
        for p in segs:
            i = 0
            while i + 4 <= len(p):
                fl = struct.unpack(">I", p[i:i + 4])[0]
                if 4 <= fl and i + fl <= len(p):
                    frames.append(p[i + 4:i + fl])
                    i += fl
                else:
                    badbytes += len(p) - i
                    break
        print("  %s: 帧 %d 个, 尾弃字节 %d" % (name, len(frames), badbytes))
        if frames:
            c = Counter((len(f), f[0]) for f in frames if f)
            print("    长度+首字节 TOP10:")
            for (ln, cmd), n in sorted(c.items(),
                                       key=lambda x: -x[1])[:10]:
                print("      len=%-4d cmd=0x%02x x%d" % (ln, cmd, n))


if __name__ == "__main__":
    main()
