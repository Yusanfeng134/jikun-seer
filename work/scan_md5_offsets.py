# -*- coding: utf-8 -*-
"""在 init body 全偏移上扫描 MD5 派生假设：

  seed = readUnsignedInt(init_body, p)     # 任意偏移
  x    = int32(seed) ^ int32(uid)
  key  = MD5(decimal(x))[:10]

对已知 (capture, key) 组合找唯一匹配偏移。
"""
import glob
import hashlib
import io
import os
import re
import sys

try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace", line_buffering=True)
except Exception:
    pass

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt  # noqa: E402

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")


def load_recs(path):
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
        recs.append((t, d, sip, int(sp), dip, int(dp), data))
    return recs


def split_frames(b):
    if b.startswith(b"<policy-file-request/>"):
        b = b[23:]
    fr = []
    pos = 0
    while pos + 4 <= len(b):
        L = int.from_bytes(b[pos:pos + 4], "big")
        if not (5 <= L <= 300000) or pos + L > len(b):
            break
        fr.append(b[pos + 4:pos + L])
        pos += L
    return fr


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def get_init_body(sniff):
    recs = load_recs(sniff)
    login = None
    for r in recs:
        if r[1] == "C2S" and len(r[6]) == 142:
            try:
                pt = m_decrypt(r[6][4:])
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login = r
                break
    if not login:
        return None, None
    sip, sp, dip, dp = login[2], login[3], login[4], login[5]
    conn = [r for r in recs
            if (r[2] == sip and r[3] == sp and r[4] == dip and r[5] == dp)
            or (r[2] == dip and r[3] == dp and r[4] == sip and r[5] == sp)]
    bufs = {}
    for t, d, _a, _b, _c, _e, data in conn:
        bufs.setdefault(d, bytearray())
        bufs[d] += data
    s2c = split_frames(bytes(bufs.get("S2C", b"")))
    for fr in s2c:
        try:
            pt = m_decrypt(fr)
        except Exception:
            continue
        if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001:
            return pt[13:], pt
    return None, None


def scan(body, uid, key, maxreport=6):
    print("body=%d uid=%d key=%r" % (len(body), uid, key))
    hits = []
    partial = []
    for p in range(0, len(body) - 3):
        seed = int.from_bytes(body[p:p + 4], "big")
        variants = {
            "s32^uid": s32(s32(seed) ^ s32(uid)),
            "u32^uid": (seed ^ uid) & 0xFFFFFFFF,
            "s32": s32(seed),
            "u32": seed,
        }
        for name, x in variants.items():
            h = hashlib.md5(str(x).encode()).hexdigest()
            cand = h[:10]
            if cand == key:
                hits.append((p, name, x, cand))
            elif cand[:4] == key[:4] or h.find(key[:4]) >= 0:
                partial.append((p, name, x, cand))
    if hits:
        for h in hits:
            print("  ★ MATCH  offset=%-5d %-10s x=%-12d md5[:10]=%s" % h)
    else:
        print("  ❌ no exact match")
        if partial:
            print("  部分匹配 %d 个，前 %d:" % (len(partial), maxreport))
            for p in partial[:maxreport]:
                print("    offset=%-5d %-10s x=%-12d md5[:10]=%s" % p)
    return hits


if __name__ == "__main__":
    # 1) 真实客户端会话：sniff_20261122_141511, key 5daadc8b6d
    pairs = [
        (r"C:\pktcap\capture_real_login\sniff_20261122_141511.txt", "5daadc8b6d"),
        (r"C:\pktcap\capture_real_login\sniff_20261122_162953.txt", "55aeaaf0dc"),
    ]
    for path, key in pairs:
        if not os.path.exists(path):
            print("missing", path)
            continue
        body, pt = get_init_body(path)
        if body is None:
            print("no init", path)
            continue
        uid = int.from_bytes(body[0:4], "big")
        print("=" * 100)
        print(path)
        scan(body, uid, key)
        # 也尝试 小号 uid
        print("  --- 以小号 uid=916411792 ---")
        scan(body, 916411792, key)
