# -*- coding: utf-8 -*-
"""逆向 Flash 版 AI 练习赛（非排位时段的机器人对战）机制。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def main():
    d = open(SRC, "rb").read()
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")

    print("=" * 72)
    print("一、「AI练习赛」中文上下文")
    print("=" * 72)
    for m in re.finditer("AI练习赛".encode("utf-8"), d):
        s = max(0, m.start() - 350)
        e = min(len(d), m.end() + 350)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:400])
        print()

    print("=" * 72)
    print("二、「人机」上下文")
    print("=" * 72)
    for m in re.finditer("人机".encode("utf-8"), d):
        s = max(0, m.start() - 300)
        e = min(len(d), m.end() + 300)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:350])
        print()

    print("=" * 72)
    print("三、AI_* 标识符")
    print("=" * 72)
    ids = sorted(set(re.findall(r"\b[A-Za-z_]*AI_[A-Za-z0-9_]*\b", txt)))
    for i in ids[:40]:
        print("  ", i)

    print("\n" + "=" * 72)
    print("四、_AI / Ai 相关方法名（可能含 AI 对战入口）")
    print("=" * 72)
    cand = sorted(set(re.findall(r"\b[A-Za-z]*[Aa]i[A-Z][A-Za-z0-9]*\b", txt)))
    # 过滤掉常见词
    skip = ("Animation", "Anim", "Chain", "Raise", "Wait", "Mail", "Rain",
            "Main", "Explain", "Obtain", "Again", "Waiting", "Detail",
            "Available", "Fail", "Pair", "Trait", "Certain", "Remain",
            "Strain", "Drain", "Trail", "Detail")
    for c in cand:
        if any(s in c for s in skip):
            continue
        print("  ", c)
    return 0


if __name__ == "__main__":
    main()
