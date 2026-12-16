# -*- coding: utf-8 -*-
"""深挖 Flash 版 RobotCoreDLL 的匹配逻辑。

已解密得到 35MB 的 AS3 字节码（含常量池字符串）。
目标：找出 Flash 版"匹配/排队/机器人填充"的判定条件。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
TARGET = os.path.join(FLASH, "RobotCoreDLL_final.bin")


def main():
    if not os.path.exists(TARGET):
        print("找不到解密产物，请先运行解密脚本")
        return 1
    body = open(TARGET, "rb").read()
    print("分析目标: %.1f MB" % (len(body) / 1024 / 1024))

    # 1. 提取所有含"匹配"的 UTF-8 中文字符串片段
    print("\n" + "=" * 70)
    print("一、含「匹配」的字符串")
    print("=" * 70)
    seen = set()
    for m in re.finditer("匹配".encode("utf-8"), body):
        s = max(0, m.start() - 40)
        e = min(len(body), m.end() + 40)
        try:
            seg = body[s:e].decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        seg = re.sub(r"[\x00-\x1f]", "", seg)
        if len(seg) > 6 and seg not in seen:
            seen.add(seg)
            print("  ", seg[:90])
        if len(seen) >= 25:
            break

    # 2. 含「机器人」的字符串
    print("\n" + "=" * 70)
    print("二、含「机器人」的字符串（前 20 条）")
    print("=" * 70)
    seen2 = set()
    for m in re.finditer("机器人".encode("utf-8"), body):
        s = max(0, m.start() - 30)
        e = min(len(body), m.end() + 30)
        try:
            seg = body[s:e].decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        seg = re.sub(r"[\x00-\x1f]", "", seg)
        if len(seg) > 5 and seg not in seen2:
            seen2.add(seg)
            print("  ", seg[:80])
        if len(seen2) >= 20:
            break

    # 3. 排队相关
    print("\n" + "=" * 70)
    print("三、含「排队」的字符串")
    print("=" * 70)
    for m in re.finditer("排队".encode("utf-8"), body):
        s = max(0, m.start() - 50)
        e = min(len(body), m.end() + 50)
        seg = re.sub(r"[\x00-\x1f]", "",
                     body[s:e].decode("utf-8", "ignore"))
        print("  ", seg[:100])

    # 4. FIGHTARENA / ARENA 协议命令
    print("\n" + "=" * 70)
    print("四、ARENA / FIGHTARENA 协议常量")
    print("=" * 70)
    cmds = set(re.findall(rb"(?:FIGHT)?ARENA_[A-Z_]{3,}", body))
    for c in sorted(cmds):
        print("  ", c.decode())

    # 5. 超时/等待相关数字与常量
    print("\n" + "=" * 70)
    print("五、超时 / 等待相关标识")
    print("=" * 70)
    words = set(re.findall(rb"[A-Za-z_][A-Za-z0-9_]{5,}", body))
    hits = [w.decode() for w in words
            if any(k in w.lower() for k in
                   (b"timeout", b"waittime", b"interval", b"cooldown",
                    b"retry", b"delay", b"robotfill", b"fillai"))]
    for h in sorted(set(hits))[:25]:
        print("  ", h)
    return 0


if __name__ == "__main__":
    main()
