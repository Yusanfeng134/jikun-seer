# -*- coding: utf-8 -*-
"""查找游戏协议命令表：在 RobotCoreDLL 的 ABC 字符串池里找命令名。

游戏协议命令通常形如：
  MAIN_LOGIN_IN / CMD_XXX / XXX_NOTICE / XXX_IN / XXX_OUT
"""
import struct
import zlib
import os
import re

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return d[:i] + zlib.decompress(d[i:])
    return d


def find_abc(body):
    nbits = body[8] >> 3
    rectbytes = (5 + nbits * 4 + 7) // 8
    pos = 8 + rectbytes + 4
    while pos + 2 <= len(body):
        v = struct.unpack("<H", body[pos:pos + 2])[0]
        code = v >> 6
        length = v & 0x3F
        p = pos + 2
        if length == 0x3F:
            length = struct.unpack("<I", body[p:p + 4])[0]
            p += 4
        if code == 82:
            return p, length
        if code == 0:
            break
        pos = p + length
    return None, None


def u30_at(b, p):
    v = 0
    for i in range(5):
        c = b[p + i]
        v |= (c & 0x7F) << (7 * i)
        if not (c & 0x80):
            return v, p + i + 1
    return v, p + 5


def parse_strings(abc):
    flags = struct.unpack("<I", abc[:4])[0]
    p = 4
    if flags & 1:
        e = abc.find(b"\x00", p)
        p = e + 1
    p += 4
    n, p = u30_at(abc, p)
    for _ in range(max(0, n - 1)):
        _v, p = u30_at(abc, p)
    n, p = u30_at(abc, p)
    for _ in range(max(0, n - 1)):
        _v, p = u30_at(abc, p)
    n, p = u30_at(abc, p)
    p += 8 * max(0, n - 1)
    n, p = u30_at(abc, p)
    strings = []
    for _ in range(max(0, n - 1)):
        sl, p = u30_at(abc, p)
        strings.append(abc[p:p + sl])
        p += sl
    return strings


def main():
    body = load("RobotCoreDLL_dec.swf")
    st, ln = find_abc(body)
    abc = body[st:st + ln]
    print("RobotCoreDLL ABC: %d 字节" % len(abc))
    strings = parse_strings(abc)
    print("字符串: %d" % len(strings))

    # 命令名模式
    pats = [
        re.compile(rb"^[A-Z][A-Z0-9_]{3,30}$"),
    ]
    cands = []
    for i, s in enumerate(strings):
        if not s or len(s) > 34:
            continue
        if not pats[0].match(s):
            continue
        txt = s.decode("ascii")
        # 过滤音乐/资源
        if txt.startswith(("BGM_", "SE_", "MAP_", "PET_", "ITEM_")):
            continue
        cands.append((i + 1, txt))

    print("\n" + "=" * 78)
    print("候选命令常量（%d 个）" % len(cands))
    print("=" * 78)
    for idx, txt in cands[:200]:
        print("  [%d] %s" % (idx, txt))

    # 特别查找
    print("\n" + "=" * 78)
    print("关键命令定位")
    print("=" * 78)
    for kw in (b"MAIN_LOGIN_IN", b"LOGIN", b"MATCH", b"PEAK", b"FIGHT",
               b"BATTLE", b"ROOM", b"BP", b"SKILL", b"SOCKET", b"SEND",
               b"RECV", b"HEART", b"BEAT", b"PING"):
        hits = [(i + 1, s.decode("ascii", "replace"))
                for i, s in enumerate(strings) if kw in s and len(s) < 40]
        if hits:
            print("\n  含 %r: %d 个" % (kw.decode(), len(hits)))
            for idx, txt in hits[:12]:
                print("    [%d] %s" % (idx, txt))


if __name__ == "__main__":
    main()
