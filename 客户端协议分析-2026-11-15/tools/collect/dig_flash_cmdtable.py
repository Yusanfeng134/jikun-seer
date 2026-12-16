# -*- coding: utf-8 -*-
"""找 Flash 版真正的协议号表：命令名 -> 数值。

Flash AS3 里协议号通常存在于 CmdId / protocol 常量表中，
或者作为 XML 配置的 tag 属性。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_final.bin")


def main():
    body = open(SRC, "rb").read()

    # 1. 找 PEAK_JIHAD_* 是否和数字配对（形如 name="PEAK_JIHAD_3V3" id="123"）
    print("=" * 72)
    print("一、PEAK_JIHAD_3V3 与数字的配对")
    print("=" * 72)
    for m in re.finditer(rb"PEAK_JIHAD_3V3", body):
        s = max(0, m.start() - 300)
        e = min(len(body), m.end() + 300)
        t = re.sub(r"[\x00-\x1f]", " ", body[s:e].decode("utf-8", "ignore"))
        t = re.sub(r"\s+", " ", t)
        print("  ·", t[:500])
        print()

    # 2. 找形如 全局常量表：大量 4-5 位数字成对出现
    print("=" * 72)
    print("二、命令行常量（含 CMD / Protocol / Id 的上下文）")
    print("=" * 72)
    for kw in [b"CmdId", b"CMD_", b"Protocol", b"protocol", b"cmdId"]:
        n = body.count(kw)
        if n:
            print("  %-12s x%d" % (kw.decode(), n))
            m = body.find(kw)
            s = max(0, m - 150)
            e = min(len(body), m + 250)
            t = re.sub(r"[\x00-\x1f]", " ", body[s:e].decode("utf-8", "ignore"))
            print("     样例:", re.sub(r"\s+", " ", t)[:260])
            print()

    # 3. 找 START / BATTLE 相关的数字命令
    print("=" * 72)
    print("三、PET_MELEE_FIGHT / PEAK_JIHAD_FREE 上下文")
    print("=" * 72)
    for name in (b"PEAK_JIHAD_FREE ", b"PEAK_JIHAD_FREE_PLAN"):
        for m in list(re.finditer(re.escape(name), body))[:2]:
            s = max(0, m.start() - 250)
            e = min(len(body), m.end() + 250)
            t = re.sub(r"[\x00-\x1f]", " ", body[s:e].decode("utf-8", "ignore"))
            print("  ·", re.sub(r"\s+", " ", t)[:400])
            print()

    # 4. 查找 AS3 类名（Peak*）
    print("=" * 72)
    print("四、Peak / Jihad 相关类名")
    print("=" * 72)
    classes = set(re.findall(rb"[A-Z][A-Za-z0-9]*(?:Peak|Jihad|Arena)[A-Za-z0-9]*", body))
    for c in sorted(classes)[:40]:
        print("  ", c.decode())
    return 0


if __name__ == "__main__":
    main()
