# -*- coding: utf-8 -*-
"""从真实客户端抓包提取「登录后 C2S 帧序列」模板（含相对时间），供协议客户端重放。

输出: E:\\seer研究室\\work\\replay_template.json
结构: {
  "source": <sniff>,
  "uid": ...,
  "server": "ip:port",
  "init_ck": <S2C 1001 result>,
  "key": "<10 字符>",
  "frames": [ {"dt_ms": <相对第一条 C2S 的毫秒>, "cmd": ..., "body_hex": "..."} ],
  "s2c_after": [ {"dt_ms": ..., "cmd": ..., "body_hex": "..."} ]
}
"""
import hashlib
import json
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt  # noqa: E402

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")


def ts_seconds(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def load(path):
    recs = []
    for ln in open(path, encoding="utf-8", errors="ignore"):
        m = PAT.search(ln)
        if not m:
            continue
        t, d, sip, sp, dip, dp, n, hx = m.groups()
        if not hx:
            continue
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        recs.append([ts_seconds(t), d, sip, int(sp), dip, int(dp), data])
    return recs


def split_frames(buf):
    if buf.startswith(b"<policy-file-request/>"):
        buf = buf[23:]
    out = []
    pos = 0
    while pos + 4 <= len(buf):
        L = int.from_bytes(buf[pos:pos + 4], "big")
        if not (5 <= L <= 300000) or pos + L > len(buf):
            break
        out.append((pos, buf[pos + 4:pos + L]))
        pos += L
    return out


def main(path, out_path):
    recs = load(path)
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    best = None
    for ck, rs in conns.items():
        rs.sort(key=lambda r: r[0])
        c2s_buf = bytearray()
        s2c_buf = bytearray()
        for r in rs:
            if r[1] == "C2S":
                c2s_buf += r[6]
            else:
                s2c_buf += r[6]
        c2s = split_frames(bytes(c2s_buf))
        s2c = split_frames(bytes(s2c_buf))
        # 找登录帧 + init
        login = None
        for off, fr in c2s:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login = pt
                break
        init = None
        for off, fr in s2c:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001 and len(pt) > 1000:
                init = pt
                break
        if not login or not init:
            continue
        (a, b) = ck
        # 服务器端
        server = None
        for r in rs:
            if 1200 <= r[5] <= 3400:
                server = "%s:%d" % (r[4], r[5])
                break
            if 1200 <= r[3] <= 3400:
                server = "%s:%d" % (r[2], r[3])
                break
        body = init[13:]
        uid = int.from_bytes(body[0:4], "big")
        seed = int.from_bytes(body[-4:], "big")
        key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10]
        init_ck = int.from_bytes(init[9:13], "big")
        # 组装 C2S 序列（登录帧之后、能用会话密钥解出的帧）
        ts = {}
        # 重新扫描：需要每个帧的时间戳 → 重新按记录累积，记录帧边界时间
        # 简化：用记录时间作为该记录所含帧的近似时间
        c2s_times = []
        pos = 0
        buf = bytearray()
        for r in rs:
            if r[1] != "C2S":
                continue
            buf += r[6]
        # 切帧同时记录时间（逐记录）
        frames = []
        times = []
        buf = bytearray()
        # 先按顺序拼接并记录每记录边界
        bounds = []
        for r in rs:
            if r[1] != "C2S":
                continue
            start = len(buf)
            buf += r[6]
            bounds.append((start, len(buf), r[0]))
        buf = bytes(buf)
        pos = 0
        while pos + 4 <= len(buf):
            L = int.from_bytes(buf[pos:pos + 4], "big")
            if not (5 <= L <= 300000) or pos + L > len(buf):
                break
            t = None
            for s, e, tt in bounds:
                if s <= pos < e:
                    t = tt
                    break
            frames.append((pos, buf[pos + 4:pos + L], t))
            pos += L
        # 找登录帧之后的帧
        first_after = None
        seq = []
        for off, fr, t in frames:
            pt = m_decrypt(fr, key.encode())
            is_login_tmf = False
            try:
                p0 = m_decrypt(fr)
                if len(p0) >= 13 and p0[0] == 0x31 and int.from_bytes(p0[1:5], "big") == 1001:
                    is_login_tmf = True
            except Exception:
                pass
            if is_login_tmf:
                first_after = t
                continue
            if first_after is None:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") < 100000:
                seq.append({
                    "dt_ms": int(round((t - first_after) * 1000)) if t is not None else 0,
                    "cmd": int.from_bytes(pt[1:5], "big"),
                    "body_hex": pt[13:].hex(),
                })
        # S2C 序列
        s2c_seq = []
        buf2 = bytearray()
        bounds2 = []
        for r in rs:
            if r[1] != "S2C":
                continue
            start = len(buf2)
            buf2 += r[6]
            bounds2.append((start, len(buf2), r[0]))
        buf2 = bytes(buf2)
        pos = 0
        s2c_first = None
        while pos + 4 <= len(buf2):
            L = int.from_bytes(buf2[pos:pos + 4], "big")
            if not (5 <= L <= 300000) or pos + L > len(buf2):
                break
            fr = buf2[pos + 4:pos + L]
            t = None
            for s, e, tt in bounds2:
                if s <= pos < e:
                    t = tt
                    break
            pt = m_decrypt(fr, key.encode())
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") < 100000:
                if s2c_first is None:
                    s2c_first = t
                s2c_seq.append({
                    "dt_ms": int(round((t - s2c_first) * 1000)) if (t is not None and s2c_first is not None) else 0,
                    "cmd": int.from_bytes(pt[1:5], "big"),
                    "body_hex": pt[13:].hex(),
                })
            pos += L
        cand = {
            "source": path,
            "server": server,
            "uid": uid,
            "init_ck": init_ck,
            "key": key,
            "seq_len": len(seq),
            "s2c_len": len(s2c_seq),
            "frames": seq,
            "s2c_after": s2c_seq,
        }
        # 选帧数最多的
        if best is None or len(seq) > best["seq_len"]:
            best = cand
    if best:
        json.dump(best, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("saved", out_path)
        print("server=%s uid=%d init_ck=0x%X key=%r frames=%d s2c=%d"
              % (best["server"], best["uid"], best["init_ck"], best["key"],
                 len(best["frames"]), len(best["s2c_after"])))
        for f in best["frames"][:50]:
            print("  +%-6dms cmd=%-6d body=%s" % (f["dt_ms"], f["cmd"], f["body_hex"][:60]))
    else:
        print("no session found")


if __name__ == "__main__":
    p = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\capture_real_login\sniff_20261122_162953.txt"
    o = sys.argv[2] if len(sys.argv) > 2 else r"E:\seer研究室\work\replay_template.json"
    main(p, o)
