# -*- coding: utf-8 -*-
"""逆向 account-httpd 登录请求的完整字段与响应处理。

线索（来自 Login2015.swf）：
  fSendLoginReq  -> account-httpd
  参数: cfmpwd / seccode / gid
  fGetLoginSucc  -> get_sid
  fStartSrvlistReq -> newmisc.taomee.com/misc.txt?type=0x05214671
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

    # 1. account-httpd 附近 3000 字节，逐段看字段
    print("=" * 72)
    print("一、account-httpd 邻域（找 URLVariables 字段）")
    print("=" * 72)
    for m in list(re.finditer(r"account-httpd", txt))[:3]:
        s = max(0, m.start() - 200)
        e = min(len(txt), m.end() + 2500)
        seg = re.sub(r"\.{2,}", " . ", txt[s:e])
        print(seg[:2600])
        print("\n" + "-" * 60 + "\n")

    # 2. 找 URLVariables / POST 相关
    print("=" * 72)
    print("二、URLVariables / POST / RequestMethod")
    print("=" * 72)
    for kw in ("URLVariables", "URLRequestMethod", "POST", "sendToURL",
               "navigateToURL", "URLLoader"):
        n = txt.count(kw)
        if n:
            print("  %-18s x%d" % (kw, n))
            i = txt.find(kw)
            s = max(0, i - 200)
            e = min(len(txt), i + 350)
            print("      ", re.sub(r"\.{2,}", " . ", txt[s:e])[:450])
            print()

    # 3. 找登录返回字段（sid / 状态码）
    print("=" * 72)
    print("三、登录响应字段猜测")
    print("=" * 72)
    for kw in ("ret", "code", "msg", "sid", "uid", "nick", "vip", "flag"):
        # 只找带引号或 $ 前缀的短字段名
        for m in list(re.finditer(r"[\.$](%s)\b" % kw, txt))[:2]:
            s = max(0, m.start() - 100)
            e = min(len(txt), m.end() + 180)
            print("  [%s] %s" % (kw, re.sub(r"\.{2,}", " . ", txt[s:e])[:260]))
    return 0


if __name__ == "__main__":
    main()
