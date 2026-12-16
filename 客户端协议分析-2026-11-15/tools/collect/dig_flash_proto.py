# -*- coding: utf-8 -*-
"""逆向 Flash 版的 protobuf 协议定义（3v3 匹配相关）。

发现：Flash 版走 com.protobuf.clientproto.*，与 Unity 版的
      45137/45139/45144 二进制帧完全不同。
"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def main():
    d = open(SRC, "rb").read()
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")

    print("=" * 72)
    print("一、全部 protobuf 消息名（匹配/对战相关）")
    print("=" * 72)
    msgs = sorted(set(re.findall(
        r"com\.protobuf\.clientproto\.[a-z0-9_]+", txt)))
    print("protobuf 消息总数: %d" % len(msgs))

    # 匹配/对战相关
    keys = ("match", "arena", "peak", "fight", "battle", "team", "room",
            "overtime", "vs", "pk", "ready")
    rel = [m for m in msgs if any(k in m for k in keys)]
    print("\n匹配/对战相关 %d 个:" % len(rel))
    for m in rel:
        print("  ", m.replace("com.protobuf.clientproto.", ""))

    print("\n" + "=" * 72)
    print("二、overtime_match（超时匹配）相关")
    print("=" * 72)
    for m in sorted(set(re.findall(r"[a-z0-9_]*overtime[a-z0-9_]*", txt))):
        print("  ", m)

    print("\n" + "=" * 72)
    print("三、room_match 相关")
    print("=" * 72)
    for m in sorted(set(re.findall(r"[a-z0-9_]*room_match[a-z0-9_]*", txt))):
        print("  ", m)

    print("\n" + "=" * 72)
    print("四、3v3 / team_game 相关")
    print("=" * 72)
    for m in sorted(set(re.findall(r"[a-z0-9_]*team_game[a-z0-9_]*", txt))):
        print("  ", m)
    return 0


if __name__ == "__main__":
    main()
