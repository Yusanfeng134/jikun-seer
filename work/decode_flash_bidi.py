# -*- coding: utf-8 -*-
"""双向解码 Flash 会话（C2S/S2C 都用会话 key），输出完整时间线。

用法: python decode_flash_bidi.py <capture.txt> <local_port> <out.txt>
"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

RX = re.compile(
    r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*(?:字节)?\s*\|\s*([0-9a-fA-F]*)")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def load(path, local_port):
    c2s = {"buf": bytearray(), "ts": []}
    s2c = {"buf": bytearray(), "ts": []}
    with open(path, "rb") as f:
        for raw in f:
            m = RX.search(raw.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            if p1 == local_port:
                c2s["buf"] += data
                c2s["ts"].append((len(c2s["buf"]), ts))
            if p2 == local_port:
                s2c["buf"] += data
                s2c["ts"].append((len(s2c["buf"]), ts))
    return c2s, s2c


def ts_at(ts_list, pos):
    for end, ts in ts_list:
        if pos < end:
            return ts
    return ts_list[-1][1] if ts_list else "?"


def split(buf, ts_list, key):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        try:
            pt = fc.m_decrypt(bytes(buf[i + 4:i + ln]), key)
        except Exception:
            break
        out.append((ts_at(ts_list, i), ln, pt))
        i += ln
    return out


def main():
    path, port, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    c2s, s2c = load(path, port)
    # 找 init
    init = None
    for ts, ln, pt in split(s2c["buf"], s2c["ts"], fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("no init")
        return 1
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    print("uid", uid, "init", len(body), "key", key)
    rows = []
    for name, buf, ts_list in (("C2S", c2s["buf"], c2s["ts"]), ("S2C", s2c["buf"], s2c["ts"])):
        for n, (ts, ln, pt) in enumerate(split(buf, ts_list, key)):
            ver = pt[0]
            cmd = int.from_bytes(pt[1:5], "big") if len(pt) >= 5 else -1
            body2 = pt[13:] if len(pt) > 13 else b""
            rows.append((ts, name, cmd, ln, body2.hex()))
    rows.sort(key=lambda r: r[0])
    lines = ["%s %s %-6d len=%-4d %s" % (ts, d, cmd, ln, hx[:170]) for ts, d, cmd, ln, hx in rows]
    open(out_path, "w", encoding="utf-8").write("\n".join(lines))
    print("written", out_path, len(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
