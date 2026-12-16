# -*- coding: utf-8 -*-
"""挖 Flash 版端口 1863/1864/1249 的使用上下文。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def ctx(d, kw, before=150, after=220, limit=8):
    print("=" * 70)
    print("【%s】" % kw)
    print("=" * 70)
    pat = str(kw).encode()
    hits = list(re.finditer(re.escape(pat), d))
    print("命中 %d 处" % len(hits))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(d), m.end() + after)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:360])
    print()


def main():
    d = open(SRC, "rb").read()
    ctx(d, "1249", limit=6)
    ctx(d, "1864", limit=4)

    # 找 appid
    print("=" * 70)
    print("【appid 相关】")
    print("=" * 70)
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")
    for m in re.finditer(r"appid[=:\"']{1,3}(\d{8,14})", txt):
        print("  appid =", m.group(1))
        s = max(0, m.start() - 80)
        e = min(len(txt), m.end() + 80)
        print("     上下文:", re.sub(r"\.{2,}", " ", txt[s:e])[:200])

    # 找 Flash 版服务器域名
    print("\n" + "=" * 70)
    print("【61.com 域名】")
    print("=" * 70)
    doms = set(re.findall(r"[a-z0-9\-\.]+\.61\.com", txt))
    for x in sorted(doms):
        print("  ", x)
    return 0


if __name__ == "__main__":
    main()
