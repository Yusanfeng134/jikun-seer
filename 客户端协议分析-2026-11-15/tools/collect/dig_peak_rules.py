# -*- coding: utf-8 -*-
"""纠正：挖巅峰圣战（PeakJihad）自己的开放时间与匹配规则。

之前误把「群星牌段位规则」当成巅峰圣战规则，此处重新确认真值。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def grab(d, kw, before=250, after=900, limit=6):
    print("=" * 72)
    print("【%s】" % kw)
    print("=" * 72)
    pat = kw.encode("utf-8")
    hits = list(re.finditer(pat, d))
    print("命中 %d 处" % len(hits))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(d), m.end() + after)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:600])
        print()


def main():
    d = open(SRC, "rb").read()

    # 巅峰圣战规则文本里的"开启时间"
    grab(d, "大师模式开放时间为", limit=3)
    grab(d, "专家模式开放时间为", limit=2)
    grab(d, "狂野模式开放时间", limit=2)
    grab(d, "竞技模式开启时间为", limit=2)

    # "巅峰圣战"规则说明整体
    print("=" * 72)
    print("【巅峰圣战排位规则 全文】")
    print("=" * 72)
    for m in re.finditer("巅峰圣战".encode("utf-8"), d):
        s = max(0, m.start() - 200)
        e = min(len(d), m.end() + 1200)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg)
        if "开启时间" in seg or "开放时间" in seg:
            print("  ·", seg[:900])
            print()
            break
    return 0


if __name__ == "__main__":
    main()
