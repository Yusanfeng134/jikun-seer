# -*- coding: utf-8 -*-
"""精确对比：官方/重聚 初始化序列 vs 我们的精简 18 帧。

核心问题：为什么我们用 100 秒才配对，重聚 10 秒？
嫌疑：进队前的前置帧不同，服务端据此判定会话"真实度"。
"""
import collections
import glob
import json
import os

CAP = r"E:\seer研究室\客户端协议分析-2026-11-15\capture"
PKT = r"C:\pktcap"

# 关注进队相关的命令
JOIN_CMDS = {45137, 45139, 45141}


def load(p):
    out = []
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def stats_for(path):
    fr = load(path)
    c2s = [f for f in fr if f.get("dir") == "C"]
    cnt = collections.Counter(int(f.get("cmd")) for f in c2s)
    return fr, c2s, cnt


def main():
    print("#" * 72)
    print("# 一、官方客户端（frames*.jsonl，抓包实测）")
    print("#" * 72)
    all_cnt = collections.Counter()
    official_seq = None
    for p in sorted(glob.glob(os.path.join(CAP, "frames*.jsonl"))):
        fr, c2s, cnt = stats_for(p)
        all_cnt.update(cnt)
        # 找第一个 45137 之前的所有 C2S
        idx = next((i for i, f in enumerate(c2s)
                    if int(f.get("cmd") or 0) == 45137), -1)
        print("%-16s 总帧=%-5d C2S=%-5d 首个45137位置=%s"
              % (os.path.basename(p), len(fr), len(c2s), idx))
        if idx > 0 and official_seq is None:
            official_seq = [int(f.get("cmd")) for f in c2s[:idx]]
    print("\n官方 C2S 命令总频次 Top15:")
    for c, n in all_cnt.most_common(15):
        print("  %-6d x%d" % (c, n))

    print("\n" + "#" * 72)
    print("# 二、我们的序列")
    print("#" * 72)
    ours = {}
    for name in ("prejoin_seq.json", "init_seq.json", "full_init_seq.json"):
        p = os.path.join(PKT, name)
        if not os.path.exists(p):
            continue
        d = json.load(open(p, encoding="utf-8"))
        seqs = d.get("seqs") if isinstance(d, dict) else d
        cmds = [int(x["cmd"]) for x in seqs if isinstance(x, dict)]
        ours[name] = cmds
        print("%-20s %d 帧: %s" % (name, len(cmds), cmds[:18]))
        print("%-20s 命令频次: %s"
              % ("", collections.Counter(cmds).most_common(8)))

    print("\n" + "#" * 72)
    print("# 三、关键命令覆盖对比")
    print("#" * 72)
    key = [45963, 9908, 1002, 41228, 1016, 46046, 43706, 45137, 45139,
           2001, 2003, 40001, 41922, 42494, 4475]
    print("%-8s %-14s %-14s %-14s %-14s" %
          ("cmd", "官方", "prejoin(18)", "init(69)", "full(182)"))
    for c in key:
        o = all_cnt.get(c, 0)
        pj = ours.get("prejoin_seq.json", []).count(c)
        i = ours.get("init_seq.json", []).count(c)
        fu = ours.get("full_init_seq.json", []).count(c)
        mark = ""
        if o > 0 and pj == 0 and i == 0 and fu == 0:
            mark = "  ← 官方有，我们缺"
        print("%-8d %-14d %-14d %-14d %-14d%s" % (c, o, pj, i, fu, mark))

    print("\n" + "#" * 72)
    print("# 四、进队前最后 10 帧对比（关键窗口）")
    print("#" * 72)
    for p in sorted(glob.glob(os.path.join(CAP, "frames*.jsonl"))):
        fr, c2s, _cnt = stats_for(p)
        idx = next((i for i, f in enumerate(c2s)
                    if int(f.get("cmd") or 0) == 45137), -1)
        if idx > 0:
            print("\n官方 %s：45137 之前的最后 12 条 C2S"
                  % os.path.basename(p))
            for f in c2s[max(0, idx - 12):idx]:
                print("   cmd=%-6s len=%-4s body=%s"
                      % (f.get("cmd"), f.get("len"),
                         str(f.get("body_hex") or "")[:40]))
            break
    pj = ours.get("prejoin_seq.json", [])
    print("\n我们 prejoin：45137 之前的最后 12 条")
    for c in pj[-13:-1]:
        print("   cmd=%-6d" % c)
    return 0


if __name__ == "__main__":
    main()
