# -*- coding: utf-8 -*-
"""深挖 Flash 版匹配规则：段位、分数、超时、填充逻辑。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
TARGET = os.path.join(FLASH, "RobotCoreDLL_final.bin")


def ctx(body, kw, before=120, after=160, limit=12):
    out = []
    seen = set()
    for m in re.finditer(kw.encode("utf-8"), body):
        s = max(0, m.start() - before)
        e = min(len(body), m.end() + after)
        seg = body[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        if len(seg) > 10 and seg not in seen:
            seen.add(seg)
            out.append(seg)
        if len(out) >= limit:
            break
    return out


def main():
    body = open(TARGET, "rb").read()
    print("目标: %.1f MB\n" % (len(body) / 1024 / 1024))

    topics = [
        ("匹配规则说明", "仅会匹配到实力相近"),
        ("优先匹配分数接近", "优先匹配分数接近"),
        ("段位匹配", "段位"),
        ("匹配超时", "匹配超时"),
        ("等待匹配", "等待匹配"),
        ("取消匹配", "取消匹配"),
        ("练习赛", "练习赛"),
        ("专家模式", "专家模式"),
    ]
    for title, kw in topics:
        segs = ctx(body, kw, limit=6)
        print("=" * 70)
        print("【%s】 关键词「%s」 命中 %d 处"
              % (title, kw, len(re.findall(kw.encode("utf-8"), body))))
        print("=" * 70)
        for s in segs:
            print("  ·", s[:180])
        print()

    # 找 1965xxx 错误码（匹配相关）
    print("=" * 70)
    print("【匹配相关错误码 errorpost】")
    print("=" * 70)
    codes = set(re.findall(rb'errorpost id="(1965\d{3})"[^>]*?dialogArr="([^"]{0,120})"', body))
    for code, dialog in sorted(codes)[:20]:
        try:
            c = code.decode()
            d = dialog.decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        print("  %s: %s" % (c, d[:110]))
    if not codes:
        # 换一种抓取方式
        for m in re.finditer(rb'1965\d{3}', body):
            s = max(0, m.start() - 60)
            e = min(len(body), m.end() + 120)
            seg = re.sub(r"[\x00-\x1f]", " ",
                         body[s:e].decode("utf-8", "ignore"))
            print("  ·", re.sub(r"\s+", " ", seg)[:150])
            if m.start() > 0 and len(codes) > 30:
                break
    return 0


if __name__ == "__main__":
    main()
