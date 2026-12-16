# -*- coding: utf-8 -*-
"""分析 Flash 版 RobotCoreDLL.swf：提取匹配相关逻辑的关键字符串。

关注点：匹配队列、机器人填充、匹配超时等关键词。
"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"

# 匹配相关中文/英文关键词
KEYWORDS_CN = ["匹配", "机器人", "排队", "队列", "等待", "巅峰", "对战", "邀请"]
KEYWORDS_EN = ["match", "Match", "robot", "Robot", "queue", "Queue",
               "waiting", "Waiting", "arena", "Arena", "peak", "Peak"]


def decompress_swf(path):
    data = open(path, "rb").read()
    sig = data[0:3]
    if sig == b"CWS":
        body = zlib.decompress(data[8:])
        return body
    if sig == b"ZWS":
        return None
    return data[8:]


def printable(bs):
    return bytes(c if 32 <= c < 127 else 46 for c in bs).decode("ascii")


def main():
    for name in ("RobotCoreDLL.swf", "RobotAppDLL.swf"):
        p = os.path.join(FLASH, name)
        if not os.path.exists(p):
            continue
        print("=" * 70)
        print(name)
        try:
            body = decompress_swf(p)
        except Exception as e:  # noqa: BLE001
            print("  解压失败:", e)
            continue
        if body is None:
            print("  LZMA 压缩，暂不支持")
            continue
        print("  解压后大小: %.1f KB" % (len(body) / 1024))

        txt = printable(body)
        print("\n  -- 匹配相关英文标识符 --")
        hits = set()
        for kw in KEYWORDS_EN:
            for m in re.finditer(r"[A-Za-z_\.]*%s[A-Za-z0-9_\.]*" % kw, txt):
                s = m.group(0)
                if len(s) >= 6:
                    hits.add(s)
        for s in sorted(hits)[:30]:
            print("    ", s[:80])

        # 中文以 UTF-8 存在于 abc 常量池
        print("\n  -- 匹配相关中文（UTF-8）--")
        for kw in KEYWORDS_CN:
            kb = kw.encode("utf-8")
            n = body.count(kb)
            if n:
                print("    %s x%d" % (kw, n))

        # 提取 URL / 命令名
        print("\n  -- URL / 路径 --")
        urls = set(re.findall(rb"https?://[A-Za-z0-9\.\-/_%?=&:]{8,}", body))
        for u in sorted(urls)[:15]:
            print("    ", u.decode("ascii", "ignore")[:90])
    return 0


if __name__ == "__main__":
    main()
