# -*- coding: utf-8 -*-
"""解析 sniff_action.py 抓包（已解密帧格式）：
[时间] DIR ip:port -> ip:port | 长度 | hex（可能多帧拼接）
输出每连接的 C2S 命令序列，重点找 45137/45139 及其前置帧。

用法: python analyze_sniff_frames.py <sniff.txt>
"""
import re
import sys

LINE = re.compile(
    r"^\[([\d:.]+)\] (C2S|S2C) (\S+):(\d+) -> (\S+):(\d+) \| (\d+) \| ([0-9a-f]*)")


def parse_frames(hexstr):
    data = bytes.fromhex(hexstr) if hexstr else b""
    frames = []
    pos = 0
    while pos + 5 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or pos + ln > len(data):
            break
        fr = data[pos:pos + ln]
        if len(fr) >= 17:
            ver = fr[4]
            cmd = int.from_bytes(fr[5:9], "big")
            uid = int.from_bytes(fr[9:13], "big")
            ck = int.from_bytes(fr[13:17], "big")
            body = fr[17:]
            frames.append((ver, cmd, uid, ck, body))
        pos += ln
    return frames


def main():
    path = sys.argv[1]
    conns = {}
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = LINE.search(line)
        if not m:
            continue
        ts, d, sip, sp, dip, dp, ln, hx = m.groups()
        key = ((sip, int(sp)), (dip, int(dp)))
        key = tuple(sorted(key))
        frs = parse_frames(hx)
        if frs:
            conns.setdefault(key, []).append((ts, d, frs))
    print("连接数:", len(conns))
    for key, recs in conns.items():
        c2s = []
        s2c = []
        for ts, d, frs in recs:
            for ver, cmd, uid, ck, body in frs:
                if d == "C2S":
                    c2s.append((ts, cmd, len(body), body))
                else:
                    s2c.append((ts, cmd, len(body), body))
        if not c2s and not s2c:
            continue
        interesting = any(c in (45137, 45139, 45144) for _t, c, _l, _b in c2s + s2c)
        print("=" * 20)
        print("conn %s:%d <-> %s:%d  C2S=%d S2C=%d  peak=%s"
              % (key[0][0], key[0][1], key[1][0], key[1][1],
                 len(c2s), len(s2c), interesting))
        if not interesting:
            # 只打印有大量 S2C 的游戏连接（登录）
            if len(s2c) < 50:
                continue
        print("C2S cmds:", [(t[1], t[2]) for t in c2s[:60]])
        print("S2C cmds:", [(t[1], t[2]) for t in s2c[:60]])
        # 45137 细节
        for i, (ts, cmd, ln, body) in enumerate(c2s):
            if cmd == 45137:
                print("  >>> %s C2S 45137 body=%s" % (ts, body.hex()))
                print("      前 25 帧 C2S:")
                for _ts, _c, _l, _b in c2s[max(0, i - 25):i]:
                    print("        %s C2S %d body=%s" % (_ts, _c, _b.hex()[:100]))
                break
        for ts, cmd, ln, body in s2c:
            if cmd == 45137:
                print("  <<< %s S2C 45137 body=%s" % (ts, body.hex()[:80]))


if __name__ == "__main__":
    main()
