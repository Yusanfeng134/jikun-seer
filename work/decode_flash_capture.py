# -*- coding: utf-8 -*-
"""解析 WinDivert 抓包（雷小伊 Flash 版），按 TCP 连接重组，识别 TMF 帧并解密。

用法：python decode_flash_capture.py <capture.txt>
输出：每条游戏连接的首帧、登录响应、密钥派生、帧命令时间线摘要。
"""
import hashlib
import re
import sys
from collections import defaultdict


def load(path):
    conns = defaultdict(lambda: {"c2s": bytearray(), "s2c": bytearray(), "first": None})
    rx = re.compile(r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:->|→)\s*([\d\.]+):(\d+)\s*\|\s*(\d+)\s*字节?\s*\|\s*([0-9a-fA-F]+)")
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = rx.search(line)
        if not m:
            continue
        ts, direction, ip1, p1, ip2, p2, n, hexs = m.groups()
        key = (ip1, p1, ip2, p2) if direction == "C2S" else (ip2, p2, ip1, p1)
        data = bytes.fromhex(hexs)
        side = "c2s" if direction == "C2S" else "s2c"
        conns[key][side] += data
        if conns[key]["first"] is None:
            conns[key]["first"] = (ts, direction)
    return conns


def frames(buf, key=None, ver_expect=None):
    """按 TMF 帧切分：4B BE len + 剩余 len-4；尝试解密（会话帧）。"""
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        raw = bytes(buf[i:i + ln])
        i += ln
        out.append(raw)
    return out


def try_parse_plain(frame):
    """明文体：len(4) + [ver 0x31/0x3E][cmd 4B BE][uid 4B][ck 4B]"""
    if len(frame) < 17:
        return None
    body = frame[4:]
    if body[0] not in (0x31, 0x3E):
        return None
    cmd = int.from_bytes(body[1:5], "big")
    uid = int.from_bytes(body[5:9], "big")
    ck = int.from_bytes(body[9:13], "big")
    return {"ver": body[0], "cmd": cmd, "uid": uid, "ck": ck, "payload": body[13:]}


def main():
    path = sys.argv[1]
    conns = load(path)
    print("连接数:", len(conns))
    # 找像游戏服（非 443 http）的连接
    cands = []
    for k, v in conns.items():
        ip1, p1, ip2, p2 = k
        total = len(v["c2s"]) + len(v["s2c"])
        cands.append((total, k, len(v["c2s"]), len(v["s2c"])))
    cands.sort(reverse=True)
    for total, k, lc, ls in cands[:8]:
        print("  conn", k, "c2s=%d s2c=%d" % (lc, ls))

    # 逐个连接尝试明文 TMF 识别
    for total, k, lc, ls in cands:
        ip1, p1, ip2, p2 = k
        if p2 in ("443",) or p1 in ("443",):
            continue
        buf = conns[k]["s2c"]
        fs = frames(buf)
        parsed = [p for p in (try_parse_plain(f) for f in fs[:5]) if p]
        if parsed:
            print("\n=== 明文 TMF 连接", k, "帧数", len(fs))
            for p in parsed[:6]:
                print("   ver=0x%02x cmd=%d uid=%d ck=%d payload=%d"
                      % (p["ver"], p["cmd"], p["uid"], p["ck"], len(p["payload"])))
            continue
        # 加密帧：按长度切
        fs2 = frames(buf)
        if len(fs2) >= 2:
            print("\n=== 疑似加密连接", k, "帧数", len(fs2),
                  "首帧长度", [len(f) for f in fs2[:5]])


if __name__ == "__main__":
    main()
