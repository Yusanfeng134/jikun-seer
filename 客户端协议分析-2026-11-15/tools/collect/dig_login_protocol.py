# -*- coding: utf-8 -*-
"""从 Login2015.swf 逆向登录协议细节。

关键类：
  SocketHelper - 网络核心
  LOGIN_URL 相关常量
  SESSION_MODE / NORMAL_MODE

目标：找到客户端连上服务器后发送的第一帧格式。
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
        return d
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return d[:i] + zlib.decompress(d[i:])
    return d


def main():
    body = load("Login2015.swf")
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")
    print("Login2015 大小: %.1f MB" % (len(body) / 1024 / 1024))

    # 1) SocketHelper 邻域
    print("\n" + "=" * 78)
    print("一、SocketHelper 邻域")
    print("=" * 78)
    for m in list(re.finditer(r"SocketHelper", txt))[:2]:
        s = max(0, m.start() - 600)
        e = min(len(txt), m.end() + 900)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print(seg[:1400])
        print()

    # 2) 查找 login/session 相关协议常量
    print("\n" + "=" * 78)
    print("二、登录协议常量")
    print("=" * 78)
    for kw in ("SESSION_MODE", "NORMAL_MODE", "USERINFO", "GAME_TYPE",
               "tmcid", "_mainSocket", "mainSocket", "isSocketOpen",
               "addCmdListener", "dispatchCmd", "get_URL_Session"):
        hits = list(re.finditer(re.escape(kw), txt))
        if not hits:
            continue
        m = hits[0]
        s = max(0, m.start() - 300)
        e = min(len(txt), m.end() + 500)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("\n[%s] x%d" % (kw, len(hits)))
        print("  ", seg[:700])

    # 3) 找 cmd 常量（协议命令号）
    print("\n" + "=" * 78)
    print("三、CMD 命令常量")
    print("=" * 78)
    for pat in (r"\b[A-Z][A-Z0-9_]{4,30}_CMD\b",
                r"\bCMD_[A-Z0-9_]{3,30}\b",
                r"\b[A-Z][A-Z0-9]{1,20}_(?:REQ|RSP|IN|OUT|NOTICE)\b"):
        ids = sorted(set(re.findall(pat, txt)))
        if ids:
            print("  %s: %d 个" % (pat, len(ids)))
            print("    ", " ".join(ids[:25]))

    # 4) 找 game 服连接相关（connectServer / link）
    print("\n" + "=" * 78)
    print("四、connectServer / link 邻域")
    print("=" * 78)
    for kw in ("connectServer", "onSocketSuccessHandler1", "loginGame",
               "getIpTxt", "_mainSocket"):
        hits = list(re.finditer(re.escape(kw), txt))
        if not hits:
            print("\n[%s] 未找到" % kw)
            continue
        m = hits[0]
        s = max(0, m.start() - 400)
        e = min(len(txt), m.end() + 600)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("\n[%s] x%d" % (kw, len(hits)))
        print("  ", seg[:800])


if __name__ == "__main__":
    main()
