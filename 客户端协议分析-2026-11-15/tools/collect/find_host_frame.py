"""离线分析：战斗连接上哪些 C2S 命令是 21 字节（可被改写成 2405 当载体）。

用途：验证 --auto-act 的可行性。2405 = 17 字节头 + 4 字节正文 = 21 字节，
只有总长 21 且正文 4 字节的命令才能原地改写成技能包。
"""
import collections
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

import sim_relay
from relay_checksum import split_frames
from seerproto import commands

CAP = os.path.join(os.path.dirname(_HERE), os.pardir, "capture")


def main():
    for d in ("live-2131", "live-2140"):
        path = os.path.join(CAP, d)
        if not os.path.isdir(path):
            continue
        c = collections.Counter()
        cand = collections.Counter()
        carry = {}
        for key, direction, seq, payload in sim_relay.packets(path):
            if direction != "C":
                continue
            buf = carry.get(key, b"") + payload
            frames, tail = split_frames(buf)
            carry[key] = tail
            for (off, total, _v, cmd, _chk) in frames:
                c[cmd] += 1
                if total == 21:
                    cand[cmd] += 1
        print("=" * 60)
        print(d, " C2S 命令 TOP:", c.most_common(8))
        print("  21 字节命令(可做载体):")
        for cmd, n in cand.most_common(10):
            print("    %-6d x%-4d %s" % (cmd, n, commands.name_of(cmd) or "?"))
        if not cand:
            print("    （无）")


if __name__ == "__main__":
    main()
