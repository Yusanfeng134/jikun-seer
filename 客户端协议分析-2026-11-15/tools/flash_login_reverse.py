# -*- coding: utf-8 -*-
"""阶段1：还原 Flash 版登录 HTTP 格式。

关键：Login2015.swf 的 AS3 常量池按类分组，登录请求相关的字符串会聚在
同一个 ABC 区域内。本脚本按"断点定位 + 邻域扫描"提取请求模板。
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


def split_runs(txt, minlen=3):
    """把 '|' 分隔的连续字符串按 . 切段，返回可读片段列表。"""
    return [s for s in txt.split(".") if len(s) >= minlen]


def main():
    body = load("Login2015.swf")
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")

    # 1. 抓取 LOGIN_URL 所在大类（前后各 3KB）
    print("#" * 74)
    print("# 一、LOGIN_URL 所在模块的完整常量序列")
    print("#" * 74)
    i = txt.find("LOGIN_URL")
    seg = txt[max(0, i - 3000): i + 3000]
    runs = split_runs(seg)
    # 只打印短小、像标识符的
    out = [r for r in runs if 3 <= len(r) <= 40 and
           re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", r)]
    print("  ".join(out))

    # 2. 找 HTTP 请求相关的所有常量和相邻串
    print("\n" + "#" * 74)
    print("# 二、httpURL / httpNetURL 邻域")
    print("#" * 74)
    for kw in ("httpURL", "httpNetURL", "onIoErrorHandler",
               "onSecurityErrorHandler", "removeHttpEvent"):
        j = txt.find(kw)
        if j < 0:
            continue
        s = max(0, j - 500)
        e = min(len(txt), j + 800)
        sub = split_runs(txt[s:e])
        sub = [r for r in sub if 2 <= len(r) <= 60]
        print("  [%s]" % kw)
        print("    " + "  ".join(sub))
        print()

    # 3. 找 getIpTxt / onLoadHandler（服务器列表）
    print("#" * 74)
    print("# 三、getIpTxt 邻域（服务器列表拉取）")
    print("#" * 74)
    j = txt.find("getIpTxt")
    if j >= 0:
        s = max(0, j - 800)
        e = min(len(txt), j + 1500)
        sub = split_runs(txt[s:e])
        sub = [r for r in sub if 2 <= len(r) <= 70]
        print("    " + "  ".join(sub))

    # 4. 所有 http:// 与 https:// 完整 URL（含端口路径）
    print("\n" + "#" * 74)
    print("# 四、全部 URL")
    print("#" * 74)
    urls = sorted(set(re.findall(r"https?://[A-Za-z0-9\.\-/_%?=&:{}]{5,140}", txt)))
    for u in urls:
        print("  ", u)
    return 0


if __name__ == "__main__":
    main()
