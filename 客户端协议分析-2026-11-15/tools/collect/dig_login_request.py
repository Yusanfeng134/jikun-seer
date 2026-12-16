# -*- coding: utf-8 -*-
"""提取 Flash 版登录请求的完整报文格式。"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def main():
    p = os.path.join(FLASH, "Login2015.swf")
    body = zlib.decompress(open(p, "rb").read()[8:])
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")

    print("=" * 70)
    print("一、fSendLoginReq 附近（登录请求构造）")
    print("=" * 70)
    for m in list(re.finditer(r"fSendLoginReq", txt))[:3]:
        s = max(0, m.start() - 700)
        e = min(len(txt), m.end() + 900)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("  ·", seg[:1100])
        print()

    print("=" * 70)
    print("二、extractToken / getNextToken 附近（token 处理）")
    print("=" * 70)
    for kw in ("extractToken", "getNextToken", "fGetLoginSucc"):
        for m in list(re.finditer(kw, txt))[:2]:
            s = max(0, m.start() - 500)
            e = min(len(txt), m.end() + 700)
            seg = re.sub(r"\.{2,}", " | ", txt[s:e])
            print("  [%s] %s" % (kw, seg[:800]))
            print()

    print("=" * 70)
    print("三、account-httpd 完整 URL")
    print("=" * 70)
    for m in list(re.finditer(r"account-httpd\.61\.com[A-Za-z0-9/_\.\?=&%\{C]*", txt))[:6]:
        s = max(0, m.start() - 60)
        e = min(len(txt), m.end() + 200)
        print("  ·", re.sub(r"\.{2,}", " | ", txt[s:e])[:320])
        print()

    print("=" * 70)
    print("四、登录相关的 query 参数拼接")
    print("=" * 70)
    for kw in ("uid=", "passwd=", "pwd=", "uin=", "submit=", "LoginReq",
               "login.jsp", "servlet", ".php?"):
        n = txt.count(kw)
        if n:
            i = txt.find(kw)
            s = max(0, i - 150)
            e = min(len(txt), i + 250)
            print("  [%s] x%d" % (kw, n))
            print("      ", re.sub(r"\.{2,}", " | ", txt[s:e])[:340])
            print()
    return 0


if __name__ == "__main__":
    main()
