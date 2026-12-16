# -*- coding: utf-8 -*-
"""用已恢复密钥 + 暴力 off 解密真实抓包游戏层帧（观察明文）。"""
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")
PATH = r"C:\pktcap\capture_real_login\sniff_20261122_141511.txt"
KEY = bytes.fromhex("35646161646338623664")  # 5daadc8b6d


def load(path):
    recs = []
    for ln in open(path, encoding="utf-8", errors="ignore"):
        m = PAT.search(ln)
        if not m:
            continue
        t, d, sip, sp, dip, dp, n, hx = m.groups()
        if not hx:
            continue
        recs.append((t, d, sip, int(sp), dip, int(dp), bytes.fromhex(hx)))
    return recs


def split(b):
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


def undiff(ct, off):
    m = len(ct)
    t = ct[m - off:] + ct[:m - off] if off else ct
    return bytes((((t[i + 1] << 3) & 0xFF) | (t[i] >> 5)) for i in range(m - 1))


def dec(u, k):
    return bytes(u[i] ^ k[i % len(k)] for i in range(len(u)))


recs = load(PATH)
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
sip, sp, dip, dp = login[2], login[3], login[4], login[5]
conn = [r for r in recs
        if (r[2] == sip and r[3] == sp and r[4] == dip and r[5] == dp)
        or (r[2] == dip and r[3] == dp and r[4] == sip and r[5] == sp)]
bufs = {}
for t, d, _a, _b, _c, _e, data in conn:
    bufs.setdefault(d, bytearray())
    bufs[d] += data
s2c = split(bytes(bufs.get("S2C", b"")))
c2s = split(bytes(bufs.get("C2S", b"")))


def try_decode(ct, tag):
    m = len(ct)
    for off in range(m):
        u = undiff(ct, off)
        p = dec(u, KEY)
        if p[:2] in (b"\x2d\x3e", b"\x2d\x31"):
            return off, p
    return None, None


print("=== 长度分布 ===")
from collections import Counter
print(Counter(len(b) for b in s2c).most_common(10))
print(Counter(len(b) for b in c2s).most_common(10))
print("\n=== S2C 解码（前 25 帧）===")
for i, ct in enumerate(s2c[:25]):
    off, p = try_decode(ct, "S2C")
    if p:
        print("  #%-2d m=%-4d off=%-3d cmd=%-5d pt=%r" % (i, len(ct), off, (p[4] << 8) | p[5], p[:60]))
    else:
        print("  #%-2d m=%-4d FAIL" % (i, len(ct)))
print("\n=== C2S 解码（前 25 帧）===")
for i, ct in enumerate(c2s[:25]):
    off, p = try_decode(ct, "C2S")
    if p:
        print("  #%-2d m=%-4d off=%-3d cmd=%-5d pt=%r" % (i, len(ct), off, (p[4] << 8) | p[5], p[:60]))
    else:
        print("  #%-2d m=%-4d FAIL" % (i, len(ct)))
