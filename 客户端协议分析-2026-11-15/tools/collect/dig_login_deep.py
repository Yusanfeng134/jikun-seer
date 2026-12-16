# -*- coding: utf-8 -*-
"""深挖 Flash 版登录接口：从 Login2015.swf 提取完整登录流程。"""
import os
import re
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def main():
    p = os.path.join(FLASH, "Login2015.swf")
    body = zlib.decompress(open(p, "rb").read()[8:])
    txt = bytes(c if 32 <= c < 127 else 46 for c in body).decode("ascii")
    btxt = body.decode("utf-8", "ignore")

    print("=" * 70)
    print("一、所有 61.com URL")
    print("=" * 70)
    urls = set(re.findall(r"https?://[A-Za-z0-9\.\-/_%?=&:\{\}]{6,120}", txt))
    for u in sorted(urls):
        if "61.com" in u:
            print("  ", u[:120])

    print("\n" + "=" * 70)
    print("二、账号/登录相关标识符")
    print("=" * 70)
    ids = sorted(set(re.findall(
        r"[A-Za-z_][A-Za-z0-9_]*(?:[Ll]ogin|Login|account|Account|passwd|Passwd|pwd|Pwd|Token|token)[A-Za-z0-9_]*",
        txt)))
    for i in ids[:40]:
        print("  ", i)

    print("\n" + "=" * 70)
    print("三、中文登录提示")
    print("=" * 70)
    cn = re.findall(r"[\u4e00-\u9fa5]{3,18}", btxt)
    keys = [c for c in cn if any(k in c for k in
                                 ("登录", "账号", "密码", "服务器", "选区",
                                  "验证", "米米", "输入"))]
    seen = set()
    for c in keys:
        if c not in seen:
            seen.add(c)
            print("  ", c)
        if len(seen) > 30:
            break

    print("\n" + "=" * 70)
    print("四、登录参数名（query/body 字段）")
    print("=" * 70)
    for kw in ("cfmpwd", "seccode", "gid", "username", "password", "uin",
               "appid", "tad", "channel"):
        n = txt.count(kw)
        if n:
            print("  %-12s x%d" % (kw, n))
            i = txt.find(kw)
            s = max(0, i - 120)
            e = min(len(txt), i + 160)
            print("      ", re.sub(r"\.{2,}", " ", txt[s:e])[:250])
    return 0


if __name__ == "__main__":
    main()
