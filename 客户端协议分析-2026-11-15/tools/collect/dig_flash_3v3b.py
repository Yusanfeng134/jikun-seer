# -*- coding: utf-8 -*-
"""逆向 Flash 版 3v3：PEAK_JIHAD_3V3 的协议号与流程。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_final.bin")


def seg(body, m, before=250, after=350):
    s = max(0, m.start() - before)
    e = min(len(body), m.end() + after)
    t = body[s:e].decode("utf-8", "ignore")
    t = re.sub(r"[\x00-\x1f]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def main():
    body = open(SRC, "rb").read()

    print("=" * 72)
    print("一、PEAK_JIHAD_3V3 全部出现位置")
    print("=" * 72)
    hits = list(re.finditer(rb"PEAK_JIHAD_3V3[A-Z0-9_]*", body))
    print("命中 %d 处" % len(hits))
    names = set(h.group(0).decode() for h in hits)
    for n in sorted(names):
        print("  ", n)

    for i, m in enumerate(hits[:6]):
        print("\n  [%d] %s" % (i + 1, seg(body, m, 200, 260)[:400]))

    print("\n" + "=" * 72)
    print("二、所有 PEAK_JIHAD_* 模式枚举")
    print("=" * 72)
    for n in sorted(set(h.group(0).decode()
                        for h in re.finditer(rb"PEAK_JIHAD_[A-Z0-9_]+", body))):
        print("  ", n)

    print("\n" + "=" * 72)
    print("三、3v3 相关的中文提示/规则")
    print("=" * 72)
    for kw in ["3V3", "3v3", "三只精灵", "三只", "随机为两位赛尔"]:
        for m in list(re.finditer(kw.encode("utf-8"), body))[:2]:
            s = seg(body, m, 100, 200)
            if "随机" in s or "规则" in s or "模式" in s:
                print("  [%s] %s" % (kw, s[:260]))
                print()

    print("=" * 72)
    print("四、协议号 451xx 附近（匹配/BP 相关）")
    print("=" * 72)
    for num in ("45137", "45139", "45141", "45144"):
        ms = list(re.finditer(num.encode(), body))
        print("  %s 命中 %d" % (num, len(ms)))
        for m in ms[:2]:
            print("     ", seg(body, m, 150, 200)[:300])
    return 0


if __name__ == "__main__":
    main()
