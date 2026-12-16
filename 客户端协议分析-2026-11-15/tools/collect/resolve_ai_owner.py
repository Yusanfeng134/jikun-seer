# -*- coding: utf-8 -*-
"""确认「排位赛 11-23 点 / AI练习赛」规则的归属（巅峰圣战 vs 群星牌）。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def main():
    d = open(SRC, "rb").read()
    key = "排位赛开启时间为每天的11点-23点".encode("utf-8")
    hits = list(re.finditer(key, d))
    print("命中 %d 处\n" % len(hits))
    for i, m in enumerate(hits, 1):
        s = max(0, m.start() - 1500)
        e = min(len(d), m.end() + 400)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg)
        titles = re.findall(r'title="([^"]{0,50})"', seg)
        descs = re.findall(r'desc="([^"]{0,50})"', seg)
        print("=" * 70)
        print("第 %d 处  附近 title: %s" % (i, titles[-4:]))
        print("          附近 desc : %s" % (descs[-4:]))
        print("          尾部片段: %s" % seg[-260:])
        print()

    # 再找「群星牌」相关规则，确认是另一个系统
    print("=" * 70)
    print("「群星牌」出现次数:", d.count("群星牌".encode("utf-8")))
    print("「巅峰圣战」出现次数:", d.count("巅峰圣战".encode("utf-8")))
    return 0


if __name__ == "__main__":
    main()
