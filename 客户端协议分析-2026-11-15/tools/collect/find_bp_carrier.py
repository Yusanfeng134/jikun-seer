"""离线分析：查找可承载 45144（正文 32 字节 / 整帧 49 字节）的 C2S 载体包。

45144 = 17 字节头 + 32 字节正文 = 49 字节。
要自动提交 BP（禁选/首发/出战），必须把某个客户端本来就会发的 49 字节包改写成它。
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
        by_len = collections.defaultdict(collections.Counter)
        carry = {}
        for key, direction, seq, payload in sim_relay.packets(path):
            if direction != "C":
                continue
            buf = carry.get(key, b"") + payload
            frames, tail = split_frames(buf)
            carry[key] = tail
            for (off, total, _v, cmd, _chk) in frames:
                by_len[total][cmd] += 1
        print("=" * 58)
        print(d, " C2S 帧长分布(前 8):")
        for ln in sorted(by_len, key=lambda x: -sum(by_len[x].values()))[:8]:
            print("   len=%-4d %s" % (ln, by_len[ln].most_common(4)))
        print("   49 字节帧(可承载 45144):", by_len[49].most_common(6) or "无")
        # BP 期间用到的命令
        print("   45144 出现:", by_len[49].get(45144, 0))


if __name__ == "__main__":
    main()
