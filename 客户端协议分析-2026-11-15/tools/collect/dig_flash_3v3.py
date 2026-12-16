# -*- coding: utf-8 -*-
"""逆向 Flash 版 3v3（休闲对战）的协议与流程。

入口：RobotCoreDLL_final.bin（已解密的 AS3 代码，33.8MB）
目标：找出 3v3 起步/匹配/BP 的命令序列与判定逻辑。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_final.bin")


def show(body, kw, before=150, after=250, limit=8, label=None):
    print("=" * 72)
    print("【%s】" % (label or kw))
    print("=" * 72)
    pat = kw.encode("utf-8") if isinstance(kw, str) else kw
    hits = list(re.finditer(re.escape(pat), body))
    print("命中 %d 处，展示前 %d" % (len(hits), min(limit, len(hits))))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(body), m.end() + after)
        seg = body[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:280])
    print()


def main():
    if not os.path.exists(SRC):
        print("找不到解密产物:", SRC)
        return 1
    body = open(SRC, "rb").read()

    show(body, "3v3", label="3v3 字面")
    show(body, "3V3", label="3V3 字面")
    show(body, "自由对战", label="自由对战")
    show(body, "休闲", limit=6, label="休闲")

    # 协议常量：竞技场/匹配相关
    print("=" * 72)
    print("【全部 *_ARENA_* / FIGHT* 常量】")
    print("=" * 72)
    cmds = set(re.findall(rb"\b(?:FIGHTARENA|ARENA|PEAK|VSNPC|BATTLE)_[A-Z0-9_]{2,}",
                          body))
    for c in sorted(cmds):
        print("  ", c.decode())

    # 找 45137/45139/45141/45144 这类数字命令在 flash 里的对应名
    print("\n" + "=" * 72)
    print("【可能的匹配/BP 协议号（45137/45139/45141/45144 上下文）】")
    print("=" * 72)
    for num in (45137, 45139, 45141, 45144):
        m = list(re.finditer(str(num).encode(), body))
        if not m:
            print("  %d: 无命中" % num)
            continue
        s = max(0, m[0].start() - 200)
        e = min(len(body), m[0].end() + 200)
        seg = re.sub(r"[\x00-\x1f]", " ", body[s:e].decode("utf-8", "ignore"))
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  %d (命中%d): %s" % (num, len(m), seg[:260]))
    return 0


if __name__ == "__main__":
    main()
