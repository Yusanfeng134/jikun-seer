# -*- coding: utf-8 -*-
"""阶段2：还原 Flash 版游戏服帧协议。

对比 Unity 版已知帧格式：
    帧头 17 字节 = [长度4][0x31][cmd4][uid4][校验4] + body
Flash 版是否相同？从 RobotCoreDLL 的 socket 处理逻辑里找。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def grab(d, kw, before=250, after=450, limit=4):
    print("=" * 72)
    print("【%s】" % kw)
    print("=" * 72)
    hits = list(re.finditer(re.escape(kw), d))
    print("命中 %d 处" % len(hits))
    for m in hits[:limit]:
        s = max(0, m.start() - before)
        e = min(len(d), m.end() + after)
        seg = d[s:e].decode("utf-8", "ignore")
        seg = re.sub(r"[\x00-\x1f]", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        print("  ·", seg[:500])
        print()


def main():
    d = open(SRC, "rb").read()
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")

    print("=== 帧格式关键标识符 ===")
    for kw in ("writeShort", "readShort", "writeInt", "readInt",
               "writeByte", "readByte", "writeUTFBytes", "readUTFBytes",
               "HEAD_LEN", "headLen", "CMD_LEN", "SocketHelper",
               "checksum", "checkSum", "writeUnsignedInt", "readUnsignedInt"):
        n = txt.count(kw)
        if n:
            print("  %-18s x%d" % (kw, n))

    print()
    grab(d, "SocketHelper", limit=3)
    grab(d, "SOCKET_DATA", limit=2)
    grab(d, "addCmdListener", limit=2)

    # 命令号：Flash 版命令通常是常量表，找 CMD_ 或 CMDID
    print("=" * 72)
    print("【命令常量】")
    print("=" * 72)
    ids = sorted(set(re.findall(r"\bC[A-Z][A-Z0-9_]{3,24}\b", txt)))
    print("C 开头大写常量 %d 个（前 40）:" % len(ids))
    for i in ids[:40]:
        print("  ", i)
    return 0


if __name__ == "__main__":
    main()
