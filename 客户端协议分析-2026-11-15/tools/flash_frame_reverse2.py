# -*- coding: utf-8 -*-
"""提取 Flash 版帧协议的完整定义：HEAD_LENGTH / 校验算法 / 命令派发。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def main():
    d = open(SRC, "rb").read()
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")

    print("=" * 72)
    print("一、帧头/校验相关字段")
    print("=" * 72)
    for kw in ("PACKAGE_MAX", "HEAD_LENGTH", "MSG_FIRST_TOKEN_LEN",
               "encode32", "decode32", "encode64low", "encode64high"):
        n = txt.count(kw)
        print("  %-22s x%d" % (kw, n))

    print("\n" + "=" * 72)
    print("二、SocketHelper 发送/接收逻辑")
    print("=" * 72)
    for kw in ("sendByteArr", "receiveFunc", "processFun", "resolve",
               "endFun", "_cmdLabelMap", "addCmdLabel", "getCmdLabel"):
        hits = list(re.finditer(re.escape(kw), txt))
        if not hits:
            continue
        m = hits[0]
        s = max(0, m.start() - 400)
        e = min(len(txt), m.end() + 700)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("  [%s] x%d" % (kw, len(hits)))
        print("      ", seg[:700])
        print()

    print("=" * 72)
    print("三、CMD 常量表（命令号映射）")
    print("=" * 72)
    # Flash 命令通常形如 CMD_XXX 或 xxxCmd
    for pat, label in ((r"\bCMD_[A-Z0-9_]{2,30}\b", "CMD_*"),
                       (r"\b[A-Z][A-Z0-9]{2,20}_IN\b", "*_IN"),
                       (r"\b[A-Z][A-Z0-9]{2,20}_OUT\b", "*_OUT")):
        ids = sorted(set(re.findall(pat, txt)))
        print("  %-10s %d 个: %s" % (label, len(ids), " ".join(ids[:25])))

    print("\n" + "=" * 72)
    print("四、protobuf 与命令绑定的证据")
    print("=" * 72)
    for m in list(re.finditer(r"player_match_action", txt))[:2]:
        s = max(0, m.start() - 350)
        e = min(len(txt), m.end() + 600)
        seg = re.sub(r"\.{2,}", " | ", txt[s:e])
        print("  ·", seg[:800])
        print()
    return 0


if __name__ == "__main__":
    main()
