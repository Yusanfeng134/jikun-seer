# -*- coding: utf-8 -*-
"""从 SWF 二进制提取可打印字符串（ABC 常量池明文），并检索网络/密钥相关关键字。"""
import re
import sys


def strings(path, minlen=4):
    data = open(path, "rb").read()
    out = []
    cur = bytearray()
    for b in data:
        if 32 <= b < 127:
            cur.append(b)
        else:
            if len(cur) >= minlen:
                out.append(cur.decode("ascii", "replace"))
            cur = bytearray()
    if len(cur) >= minlen:
        out.append(cur.decode("ascii", "replace"))
    return out


if __name__ == "__main__":
    path = sys.argv[1]
    outpath = sys.argv[2]
    pats = sys.argv[3:] or [
        "Socket", "ncrypt", "MEncrypt", "MDecrypt", "MessageEncrypt", "initKey",
        "KeyString", "session", "Session", "1016", "GET_SESSION", "2d31", "2d3e",
        "UDPSocket", "GameSocket", "serial", "MSerial", "36c7dbcf", "0x2d",
        "game", "Game", "protocol", "Protocol", "send", "Send",
    ]
    ss = strings(path)
    with open(outpath, "w", encoding="utf-8") as f:
        for s in ss:
            if any(p in s for p in pats):
                f.write(s + "\n")
    print("total strings:", len(ss), "-> saved", outpath)
