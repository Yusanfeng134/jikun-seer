# -*- coding: utf-8 -*-
"""解密真实客户端抓包中的游戏层帧，观察明文结构。"""
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt          # TMF
from crypto10 import mdecrypt as game_dec   # 游戏层（10 字节 key）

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


recs = load(PATH)
# find login conn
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
print("C2S raw=%d S2C raw=%d" % (len(bufs.get("C2S", b"")), len(bufs.get("S2C", b""))))
s2c = split(bytes(bufs.get("S2C", b"")))
c2s = split(bytes(bufs.get("C2S", b"")))
print("S2C frames=%d C2S frames=%d" % (len(s2c), len(c2s)))

# classify TMF vs game
print("\n=== S2C classification ===")
for i, b in enumerate(s2c[:40]):
    try:
        pt = m_decrypt(b)
    except Exception:
        pt = b""
    tmf = len(pt) >= 13 and pt[0] in (0x31, 0x3E)
    if tmf:
        cmd = int.from_bytes(pt[1:5], "big")
        print("  #%-2d len=%-5d TMF cmd=%-6d body=%d" % (i, len(b), cmd, len(pt) - 13))
    else:
        try:
            g = game_dec(b, KEY)
        except Exception:
            g = b""
        ok = g[:2] in (b"\x2d\x3e", b"\x2d\x31")
        print("  #%-2d len=%-5d GAME ok=%s head=%s ascii=%r" % (i, len(b), ok, g[:24].hex(), g[:40]))
        if i < 30 and len(b) > 100:
            print("      first128=%r" % g[:128])
            print("      hex=%s" % g[:64].hex())
print("\n=== C2S classification ===")
for i, b in enumerate(c2s[:40]):
    try:
        pt = m_decrypt(b)
    except Exception:
        pt = b""
    tmf = len(pt) >= 13 and pt[0] in (0x31, 0x3E)
    if tmf:
        print("  #%-2d len=%-5d TMF cmd=%-6d" % (i, len(b), int.from_bytes(pt[1:5], "big")))
    else:
        try:
            g = game_dec(b, KEY)
        except Exception:
            g = b""
        print("  #%-2d len=%-5d GAME head=%s ascii=%r" % (i, len(b), g[:16].hex(), g[:32]))
