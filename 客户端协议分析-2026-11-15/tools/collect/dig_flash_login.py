# -*- coding: utf-8 -*-
"""逆向 Flash 版登录链路：从 Client.swf 加载器找登录流程。"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load_swf_body(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d[8:]
    # 6 字节头 + zlib
    idx = d.find(b"\x78\xda")
    if 0 <= idx <= 16:
        return zlib.decompress(d[idx:])
    return d


def main():
    for name in ("Client_dec.swf", "Login2015.swf"):
        p = os.path.join(FLASH, name)
        if not os.path.exists(p):
            continue
        d = open(p, "rb").read()
        txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")
        print("=" * 66)
        print(name, "%.1f KB" % (len(d) / 1024))
        low = txt.lower()
        for kw in ("token", "refresh", "account-co", "login", "oauth",
                   "session", "appid", "duid", "server", "url"):
            n = low.count(kw)
            if n:
                print("  %-14s x%d" % (kw, n))

        # 提取 URL
        urls = set(re.findall(r"https?://[A-Za-z0-9\.\-/_%?=&:]{8,90}", txt))
        if urls:
            print("  --- URL ---")
            for u in sorted(urls)[:20]:
                print("     ", u[:110])

        # 中文提示（登录相关）
        cn = re.findall("[\u4e00-\u9fa5]{4,20}", txt)
        if cn:
            keys = [c for c in cn if any(k in c for k in
                                         ("登录", "账号", "密码", "服务器", "选区", "验证"))]
            print("  --- 中文提示 ---")
            for c in sorted(set(keys))[:15]:
                print("     ", c)
        print()


if __name__ == "__main__":
    main()
