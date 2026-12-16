# -*- coding: utf-8 -*-
"""分析 XM Seer 登录器：确认是否用 Flash（swf）+ 找出启动参数与服务器。"""
import os
import re

XM = r"C:\Users\陈富楚\Desktop\赛尔号\XM Seer登录器 ver 1.5.2.exe"


def ascii_around(data, kw, before=120, after=200, limit=6):
    out = []
    for m in list(re.finditer(re.escape(kw), data))[:limit]:
        s = max(0, m.start() - before)
        e = min(len(data), m.end() + after)
        seg = bytes(c if 32 <= c < 127 else 46 for c in data[s:e]).decode("ascii")
        out.append(seg)
    return out


def main():
    d = open(XM, "rb").read()
    print("文件: %.1f MB" % (len(d) / 1024 / 1024))

    print("\n" + "=" * 66)
    print("一、SWF 相关上下文")
    print("=" * 66)
    for kw in [b"SWF", b"swf"]:
        for s in ascii_around(d, kw):
            print("  ·", s[:260])
            print()

    print("=" * 66)
    print("二、URL / 服务器地址")
    print("=" * 66)
    urls = set(re.findall(rb"https?://[A-Za-z0-9\.\-/_%?=&:]{8,90}", d))
    for u in sorted(urls):
        t = u.decode("ascii", "ignore")
        if any(k in t for k in ("61.com", "seer", "flash", "swf", "pep")):
            print("  ", t[:110])

    print("\n" + "=" * 66)
    print("三、关键 DLL / 模块引用")
    print("=" * 66)
    for kw in [b".dll", b".ocx"]:
        mods = set(re.findall(rb"[A-Za-z0-9_\-\.]{3,30}(?:\.dll|\.ocx)", d))
        for m in sorted(mods)[:60]:
            t = m.decode("ascii", "ignore")
            if any(k in t.lower() for k in ("flash", "pep", "ax", "swf",
                                           "scm", "seer")):
                print("  ", t)
        break

    print("\n" + "=" * 66)
    print("四、命令行参数风格")
    print("=" * 66)
    for kw in [b"--", b"-url", b"-file", b"movie", b"param="]:
        hits = ascii_around(d, kw, 60, 120, 3)
        for s in hits:
            if len(s.strip(".")) > 10:
                print("  [%s] %s" % (kw.decode(), s[:180]))
    return 0


if __name__ == "__main__":
    main()
