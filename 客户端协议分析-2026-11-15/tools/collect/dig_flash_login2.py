# -*- coding: utf-8 -*-
"""从 Flash 主代码找登录链路：token 获取、会话建立、服务器选择。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def show(d, kw, before=200, after=350, limit=4):
    print("=" * 70)
    print("【%s】" % kw)
    print("=" * 70)
    pat = kw.encode("utf-8") if isinstance(kw, str) else kw
    hits = list(re.finditer(re.escape(pat), d))
    print("命中 %d 处" % len(hits))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(d), m.end() + after)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:430])
        print()


def main():
    d = open(SRC, "rb").read()
    print("目标: %.1f MB\n" % (len(d) / 1024 / 1024))

    show(d, "seerlogin", limit=3)
    show(d, "account-co", limit=3)
    show(d, "loginserver", limit=3)

    # 中文登录提示
    print("=" * 70)
    print("【中文登录相关】")
    print("=" * 70)
    for kw in ("登录成功", "登录失败", "正在登录", "选择服务器", "用户名", "密码输入"):
        n = d.count(kw.encode("utf-8"))
        if n:
            print("  %-10s x%d" % (kw, n))

    # 找 token 相关标识符
    print("\n" + "=" * 70)
    print("【token 相关标识符】")
    print("=" * 70)
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")
    ids = sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*[Tt]oken[A-Za-z0-9_]*", txt)))
    for i in ids[:30]:
        print("  ", i)

    # 找 1863/1864 端口常量
    print("\n" + "=" * 70)
    print("【端口/服务器相关】")
    print("=" * 70)
    for num in ("1863", "1864", "1249", "ip.txt", "unity-ip"):
        print("  %-10s x%d" % (num, txt.count(num)))
    return 0


if __name__ == "__main__":
    main()
