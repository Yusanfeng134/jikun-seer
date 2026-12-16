# -*- coding: utf-8 -*-
"""更宽的 MD5 派生假设扫描（对 init body 每个 4 字节窗口 + 多种组合公式）。"""
import hashlib
import itertools
import re
import sys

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
        return None
    sip, sp, dip, dp = login[2], login[3], login[4], login[5]
    conn = [r for r in recs
            if (r[2] == sip and r[3] == sp and r[4] == dip and r[5] == dp)
            or (r[2] == dip and r[3] == dp and r[4] == sip and r[5] == sp)]
    bufs = {}
    for t, d, _a, _b, _c, _e, data in conn:
        bufs.setdefault(d, bytearray())
        bufs[d] += data
    for fr in split_frames(bytes(bufs.get("S2C", b""))):
        try:
            pt = m_decrypt(fr)
        except Exception:
            continue
        if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001:
            return pt[13:]
    return None


def variants(seed_be, seed_le, uid):
    """生成若干字符串输入变体。"""
    out = {}
    for tag, seed in (("be", seed_be), ("le", seed_le)):
        s = s32(seed)
        u = s32(uid)
        out["%s_s32xor_uid" % tag] = str(s32(s ^ u))
        out["%s_u32xor_uid" % tag] = str((seed ^ uid) & 0xFFFFFFFF)
        out["%s_s32" % tag] = str(s)
        out["%s_u32" % tag] = str(seed)
        out["%s_s32xor_uid+uid" % tag] = str(s32(s ^ u)) + str(uid)
        out["%s_uid+s32xor" % tag] = str(uid) + str(s32(s ^ u))
        out["%s_hex_s32xor" % tag] = format((s ^ u) & 0xFFFFFFFF, "x")
        out["%s_hex_s32xor08" % tag] = format((s ^ u) & 0xFFFFFFFF, "08x")
        out["%s_s32+uid" % tag] = str(s) + str(uid)
    return out


def match_key(cand, key):
    """cand: md5[:10]; 与 key 对比，含旋转。"""
    if cand == key:
        return "exact"
    n = len(key)
    for rot in range(1, n):
        if cand == key[rot:] + key[:rot]:
            return "rot%d" % rot
    if key.startswith(cand) or cand.startswith(key):
        return "prefix"
    return None


def scan(body, uid, key, label, maxshow=5):
    print("=" * 100)
    print("%s body=%d uid=%d key=%r" % (label, len(body), uid, key))
    hits = []
    for p in range(0, len(body) - 3):
        seed_be = int.from_bytes(body[p:p + 4], "big")
        seed_le = int.from_bytes(body[p:p + 4], "little")
        for vtag, s in variants(seed_be, seed_le, uid).items():
            h = hashlib.md5(s.encode()).hexdigest()
            m = match_key(h[:10], key)
            if m:
                hits.append((p, vtag, s, h[:10], m))
            # 也试 md5 后取其他位置（key 可能不是前 10）
            for k in (0,):
                pass
    if hits:
        for h in hits[:20]:
            print("  ★ offset=%-5d formula=%-22s input=%-14r md5[:10]=%s match=%s" % h)
        print("  total hits %d" % len(hits))
    else:
        print("  ❌ no hit")
    return hits


if __name__ == "__main__":
    samples = [
        (r"C:\pktcap\capture_real_login\sniff_20261122_141511.txt", "5daadc8b6d"),
        (r"C:\pktcap\capture_real_login\sniff_20261122_162953.txt", "55aeaaf0dc"),
    ]
    for path, key in samples:
        body = get_init_body(path)
        if not body:
            print("no init", path)
            continue
        uid = int.from_bytes(body[0:4], "big")
        scan(body, uid, key, path)
        scan(body, 916411792, key, path + " (小号uid)")
