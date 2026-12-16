# -*- coding: utf-8 -*-
"""逆向分析官方/重聚客户端的初始化序列，与我们的 18 帧对比。

数据源：capture\\frames*.jsonl（每行一帧：dir/len/cmd/userID/body_hex）
输出：登录后 C2S 序列、命令频次、与我们 init_seq 的差异。
"""
import collections
import glob
import json
import os
import sys

CAP = r"E:\seer研究室\客户端协议分析-2026-11-15\capture"
PKT = r"C:\pktcap"


def load_frames(path):
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def find_login_idx(frames):
    """找 S2C 1001（登录数据）之后的位置。"""
    for i, f in enumerate(frames):
        if f.get("dir") == "S" and f.get("cmd") == 1001 and int(f.get("len") or 0) > 1000:
            return i
    return -1


def summarize(path):
    frames = load_frames(path)
    print("=" * 70)
    print("文件:", os.path.basename(path), " 总帧数:", len(frames))
    if not frames:
        return
    i0 = find_login_idx(frames)
    print("S2C 1001(登录数据) 位置:", i0)
    start = i0 if i0 >= 0 else 0
    seg = frames[start:start + 120]
    c2s = [f for f in seg if f.get("dir") == "C"]
    print("登录后前 120 帧内的 C2S 帧数:", len(c2s))
    print("\n--- 登录后 C2S 序列（前 40 条）---")
    for n, f in enumerate(c2s[:40], 1):
        body = str(f.get("body_hex") or "")
        print("%2d. cmd=%-6s len=%-4s body=%s"
              % (n, f.get("cmd"), f.get("len"), body[:60]))
    cnt = collections.Counter(f.get("cmd") for f in c2s)
    print("\n--- C2S 命令频次（登录后 120 帧内）---")
    for cmd, c in cnt.most_common(20):
        print("  cmd=%-6s x%d" % (cmd, c))
    return frames


def our_init():
    """读我们自己的初始化序列。"""
    print("=" * 70)
    print("我方初始化序列文件")
    for name in ("init_seq.json", "full_init_seq.json", "prejoin_seq.json"):
        p = os.path.join(PKT, name)
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print("  %s 读取失败: %s" % (name, e))
            continue
        seqs = d.get("seqs") if isinstance(d, dict) else d
        if not isinstance(seqs, list):
            print("  %s 结构未知: %s" % (name, str(d)[:120]))
            continue
        print("\n  %s: %d 帧" % (name, len(seqs)))
        for i, it in enumerate(seqs[:30], 1):
            if isinstance(it, dict):
                print("    %2d. cmd=%-6s body=%s"
                      % (i, it.get("cmd"), str(it.get("body"))[:50]))
            else:
                print("    %2d. %s" % (i, str(it)[:60]))
        print("    命令序列:", [str(x.get("cmd")) for x in seqs if isinstance(x, dict)])


def main():
    files = sorted(glob.glob(os.path.join(CAP, "frames*.jsonl")))
    if not files:
        print("没有 frames*.jsonl")
        return 1
    for p in files:
        summarize(p)
    our_init()
    return 0


if __name__ == "__main__":
    sys.exit(main())
