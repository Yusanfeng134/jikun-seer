# -*- coding: utf-8 -*-
"""解码 capture_6v6c 中 Flash 会话：登录 → init → 派生会话 key → 解出全部帧命令时间线。

用法: python decode_flash_session_full.py <capture.txt> <local_port>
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


def frames_with_ts(buf, ts_list, key):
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
        out.append((i, ln, pt, ts_at(ts_list, i)))
        i += ln
    return out, i


def main():
    path = sys.argv[1]
    port = sys.argv[2]
    c2s, s2c = load(path, port)
    print("c2s", len(c2s["buf"]), "s2c", len(s2c["buf"]))
    cf, cend = frames_with_ts(c2s["buf"], c2s["ts"], fc.KEY)
    sf, send = frames_with_ts(s2c["buf"], s2c["ts"], fc.KEY)
    print("fixed-key frames: c2s", len(cf), "consumed", cend, "| s2c", len(sf), "consumed", send)
    for i, (off, ln, pt, ts) in enumerate(cf[:5]):
        print("  C2S", ts, "len", ln, "cmd", int.from_bytes(pt[1:5], "big"), "body", pt[13:45].hex())
    init = None
    for off, ln, pt, ts in sf:
        cmd = int.from_bytes(pt[1:5], "big")
        if cmd == 1001 and len(pt) > 1000:
            init = (off, ln, pt, ts)
            break
    if not init:
        print("no init")
        return 1
    off, ln, pt, ts = init
    body = pt[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    print("init ts", ts, "frame", ln, "body", len(body), "uid", uid, "seed", hex(seed & 0xFFFFFFFF))
    keys = {}
    x = s32(s32(seed) ^ s32(uid))
    keys["md5_int32"] = hashlib.md5(str(x).encode()).hexdigest()[:10].encode()
    keys["md5_uid_seed"] = hashlib.md5(("%d%d" % (uid, seed & 0xFFFFFFFF)).encode()).hexdigest()[:10].encode()
    # 登录后 C2S 帧尝试用各 key 解，看哪把能解出 ver=0x31
    for name, key in keys.items():
        try:
            fr, end = frames_with_ts(c2s["buf"], c2s["ts"], key)
        except Exception:
            continue
        vers = [int.from_bytes(f[2][:1], "big") for f in fr[:20]]
        print("key", name, key, "c2s frames", len(fr), "vers", vers[:10])
    # 用登录 key（固定）已知第一个帧；假设会话 key=md5_int32，继续解码全部
    key = keys["md5_int32"]
    fr, end = frames_with_ts(c2s["buf"], c2s["ts"], key)
    print("session-key c2s frames", len(fr), "consumed", end, "/", len(c2s["buf"]))
    out = []
    for off, ln, pt, ts2 in fr:
        ver = pt[0]
        cmd = int.from_bytes(pt[1:5], "big") if len(pt) >= 5 else -1
        body2 = pt[13:] if len(pt) > 13 else b""
        out.append("%s C2S len=%-4d ver=0x%02X cmd=%-8d body=%s" % (
            ts2, ln, ver, cmd, body2.hex()[:120]))
    open(r"E:\seer研究室\work\flash_session_timeline_%s.txt" % port, "w",
         encoding="utf-8").write("\n".join(out))
    print("timeline written, first 40:")
    for line in out[:40]:
        print(" ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
