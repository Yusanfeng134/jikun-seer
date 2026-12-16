# -*- coding: utf-8 -*-
"""从 H5 版 Unity WebGL wasm 中提取协议常量与服务器地址。

目标：确认 H5 版与桌面 Unity 版是否使用同一套协议（45137/45139 等）。
"""
import os
import re

H5 = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\h5"
SRC = os.path.join(H5, "seer.wasm.gz")


def main():
    d = open(SRC, "rb").read()
    print("wasm 大小: %.1f MB  头: %s" % (len(d) / 1024 / 1024, d[:8]))

    print("\n" + "=" * 66)
    print("一、关键字符串检索")
    print("=" * 66)
    keys = [b"45137", b"45139", b"45141", b"45144", b"45136",
            b"unity-ip", b"ip.txt", b"seer-login-ip", b"account-co",
            b"seerh5login", b"PeakJihad", b"peak", b"jihad",
            b"WebSocket", b"ws://", b"wss://"]
    for k in keys:
        n = d.count(k)
        if n:
            print("  %-18s x%d" % (k.decode(), n))

    print("\n" + "=" * 66)
    print("二、URL / 域名")
    print("=" * 66)
    urls = set(re.findall(rb"https?://[A-Za-z0-9\.\-/_%?=&:]{10,}", d))
    for u in sorted(urls)[:30]:
        print("  ", u.decode("ascii", "ignore")[:110])

    print("\n" + "=" * 66)
    print("三、61.com 域名")
    print("=" * 66)
    doms = set(re.findall(rb"[a-z0-9\-\.]+\.61\.com", d))
    for x in sorted(doms)[:30]:
        print("  ", x.decode())

    print("\n" + "=" * 66)
    print("四、IP:端口 字样（服务器列表）")
    print("=" * 66)
    ips = set(re.findall(rb"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d{2,5}\b", d))
    for x in sorted(ips)[:20]:
        print("  ", x.decode())
    return 0


if __name__ == "__main__":
    main()
