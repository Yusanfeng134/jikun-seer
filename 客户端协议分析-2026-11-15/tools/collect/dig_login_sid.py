# -*- coding: utf-8 -*-
"""找 Flash 版 sid 获取接口与服务器列表请求。"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def grab(txt, kw, before=400, after=600, limit=3):
    print("=" * 70)
    print("【%s】" % kw)
    print("=" * 70)
    hits = list(re.finditer(re.escape(kw), txt))
    print("命中 %d 处" % len(hits))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(txt), m.end() + after)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("  ·", seg[:900])
        print()


def main():
    p = os.path.join(FLASH, "Login2015.swf")
    body = zlib.decompress(open(p, "rb").read()[8:])
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")

    grab(txt, "get_sid", limit=3)
    grab(txt, "fStartSrvlistReq", limit=2)
    grab(txt, "fGetSrvlistSucc", limit=2)

    print("=" * 70)
    print("【所有含 sid 的标识符】")
    print("=" * 70)
    ids = sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*[sS]id[A-Za-z0-9_]*", txt)))
    for i in ids[:40]:
        print("  ", i)

    print("\n" + "=" * 70)
    print("【newmisc.taomee.com 接口编号】")
    print("=" * 70)
    for m in re.finditer(r"newmisc\.taomee\.com/misc\.txt\?type=(0x[0-9A-Fa-f]+)", txt):
        print("  ", m.group(1))
    return 0


if __name__ == "__main__":
    main()
