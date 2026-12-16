# -*- coding: utf-8 -*-
"""挖 Flash 版 3v3 超时匹配（player_overtime_match）的字段与逻辑。"""
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
SRC = os.path.join(FLASH, "RobotCoreDLL_dec.swf")


def main():
    d = open(SRC, "rb").read()
    txt = bytes(c if 32 <= c < 127 else 46 for c in d).decode("ascii")

    print("=" * 72)
    print("一、player_overtime_match 字段定义（周边字符串）")
    print("=" * 72)
    for m in re.finditer(r"player_overtime_match_\w+", txt):
        s = max(0, m.start() - 400)
        e = min(len(txt), m.end() + 400)
        seg = txt[s:e]
        seg = re.sub(r"\.{2,}", " ", seg)
        print("  ·", seg[:420])
        print()

    print("=" * 72)
    print("二、player_match_action 字段定义")
    print("=" * 72)
    for m in re.finditer(r"player_match_action_\w+", txt):
        s = max(0, m.start() - 400)
        e = min(len(txt), m.end() + 400)
        seg = re.sub(r"\.{2,}", " ", txt[s:e])
        print("  ·", seg[:420])
        print()
        break

    print("=" * 72)
    print("三、match_room_info / match_group_info 字段")
    print("=" * 72)
    for name in ("match_room_info", "match_group_info", "match_room_stat_rsp"):
        for m in re.finditer(name, txt):
            s = max(0, m.start() - 150)
            e = min(len(txt), m.end() + 300)
            seg = re.sub(r"\.{2,}", " ", txt[s:e])
            print("  [%s] %s" % (name, seg[:380]))
            print()
            break
    return 0


if __name__ == "__main__":
    main()
