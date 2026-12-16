# -*- coding: utf-8 -*-
"""提取 Flash 版登录的完整常量表（顺序推断请求字段）。

AS3 字符串池按类内出现顺序排列，连续的短字符串往往是
同一个 URLVariables / 响应解析里用到的字段名。
"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d[8:]
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return zlib.decompress(d[i:])
    return d


def main():
    body = load("Login2015.swf")
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")

    # 定位 LOGIN_URL 附近 - 这是登录请求的核心区
    print("=" * 72)
    print("一、LOGIN_URL 邻域（登录请求构造处）")
    print("=" * 72)
    i = txt.find("LOGIN_URL")
    if i > 0:
        seg = txt[max(0, i - 900): i + 1200]
        # 把连续的可读片段按 | 分开
        print(re.sub(r"\.{2,}", " | ", seg)[:2200])

    print("\n" + "=" * 72)
    print("二、session / USERINFO 相关字段")
    print("=" * 72)
    for kw in ("session", "USERINFO", "SESSION_MODE", "NORMAL_MODE",
               "_robotInfoFun", "GAME_TYPE", "tmcid"):
        for m in list(re.finditer(r"\b%s\b" % kw, txt))[:2]:
            s = max(0, m.start() - 250)
            e = min(len(txt), m.end() + 400)
            print("  [%s]" % kw, re.sub(r"\.{2,}", " | ", txt[s:e])[:560])
            print()

    # 三、找纯数字/字母组合的"魔法常量"（可能是登录接口的 game 标识）
    print("=" * 72)
    print("三、可能的 game/session 标识常量")
    print("=" * 72)
    cands = re.findall(r"\b([0-9a-fA-F]{16,40}|[A-Z][A-Z0-9_]{6,24})\b", txt)
    from collections import Counter
    for c, n in Counter(cands).most_common(25):
        print("  %-32s x%d" % (c, n))
    return 0


if __name__ == "__main__":
    main()
