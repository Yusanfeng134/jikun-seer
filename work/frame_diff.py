# -*- coding: utf-8 -*-
"""官方抓包 vs 自研客户端 帧序列差异分析。

用法:
  python frame_diff.py <官方抓包.txt> <自研帧日志.txt> [--out 报告.md]

官方抓包行格式（sniff_action.py）:
  [HH:MM:SS.mmm] C2S ip:port -> ip:port | len | hex(明文帧)
  明文帧 = [4B len][1B ver][4B cmd][4B uid][4B ck][body]

自研帧日志格式（FLASH_FRAME_DUMP=1）:
  HH:MM:SS C2S <cmd> <bodyhex>
"""
import difflib
import os
import re
import sys

OFF_RE = re.compile(r"\[(\d\d:\d\d:\d\d\.\d+)\]\s+(C2S|S2C)\s+[^|]+\|\s*(\d+)\s*\|\s*([0-9a-fA-F]+)")
OUR_RE = re.compile(r"^(\d\d:\d\d:\d\d)\s+(C2S|S2C)\s+(\d+)\s*([0-9a-fA-F]*)")


def parse_official(path):
    out = {"C2S": [], "S2C": []}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = OFF_RE.search(line)
            if not m:
                continue
            ts, dirn, ln, hx = m.groups()
            try:
                b = bytes.fromhex(hx)
            except ValueError:
                continue
            if len(b) < 17 or b[4] not in (0x31, 0x3E):
                continue
            cmd = int.from_bytes(b[5:9], "big")
            out[dirn].append((ts, cmd, b[17:]))
    return out


def parse_ours(path):
    out = {"C2S": [], "S2C": []}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = OUR_RE.search(line.strip())
            if not m:
                continue
            ts, dirn, cmd_s, hx = m.groups()
            try:
                cmd = int(cmd_s)
                body = bytes.fromhex(hx) if hx else b""
            except ValueError:
                continue
            out[dirn].append((ts, cmd, body))
    return out


def diff_cmds(off, ours):
    a = [c for _t, c, _b in off]
    b = [c for _t, c, _b in ours]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    missing = []
    extra = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("delete", "replace"):
            missing.extend(off[i1:i2])
        if tag in ("insert", "replace"):
            extra.extend(ours[j1:j2])
    return missing, extra


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out_path = None
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        if i + 1 < len(sys.argv):
            out_path = sys.argv[i + 1]
    if len(args) < 2:
        print("用法: python frame_diff.py <官方抓包> <自研帧日志> [--out md]")
        return 2
    off = parse_official(args[0])
    ours = parse_ours(args[1])
    md = ["# 帧序列差异：官方 vs 自研", "",
          "- 官方：%s（C2S %d 帧 / S2C %d 帧）"
          % (os.path.basename(args[0]), len(off["C2S"]), len(off["S2C"])),
          "- 自研：%s（C2S %d 帧 / S2C %d 帧）"
          % (os.path.basename(args[1]), len(ours["C2S"]), len(ours["S2C"])), ""]
    for dirn in ("C2S", "S2C"):
        missing, extra = diff_cmds(off[dirn], ours[dirn])
        md.append("## %s 官方有、自研缺失的帧（%d）" % (dirn, len(missing)))
        if missing:
            md.append("| 时间 | cmd | body(hex 前80) |")
            md.append("|---|---|---|")
            for ts, cmd, body in missing[:60]:
                md.append("| %s | %d (0x%X) | %s |"
                          % (ts, cmd, cmd, body.hex()[:80]))
        else:
            md.append("（无）")
        md.append("")
        md.append("## %s 自研多出的帧（%d）" % (dirn, len(extra)))
        if extra:
            md.append("| 时间 | cmd | body(hex 前80) |")
            md.append("|---|---|---|")
            for ts, cmd, body in extra[:40]:
                md.append("| %s | %d (0x%X) | %s |" % (ts, cmd, cmd, body.hex()[:80]))
        else:
            md.append("（无）")
        md.append("")
    text = "\n".join(md)
    print(text)
    out = out_path or os.path.join(os.path.dirname(os.path.abspath(args[1])),
                                   "帧差异报告.md")
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("\n已保存:", out)
    except OSError as e:
        print("保存失败:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
