# -*- coding: utf-8 -*-
"""验证 MainEntry.initKey 派生算法：

  seed = int(signed 32bit) of first 4 bytes of TMF 1001 response body
  x = seed ^ actorInfo.userID   (AS3 int arithmetic)
  md5 = MD5(x.toString())   (decimal string, 负号保留)
  key = md5[0:10]
"""
import hashlib
import re
import sys

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt  # noqa: E402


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


def to_s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def md5_dec(x):
    return hashlib.md5(str(x).encode()).hexdigest()


def check(sniff, uid, recovered_key):
    recs = load(sniff)
    # login C2S frame 142B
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
        print("no login in", sniff)
        return
    sip, sp, dip, dp = login[2], login[3], login[4], login[5]
    conn = [r for r in recs
            if (r[2] == sip and r[3] == sp and r[4] == dip and r[5] == dp)
            or (r[2] == dip and r[3] == dp and r[4] == sip and r[5] == sp)]
    bufs = {}
    for t, d, _a, _b, _c, _e, data in conn:
        bufs.setdefault(d, bytearray())
        bufs[d] += data
    s2c = split_frames(bytes(bufs.get("S2C", b"")))
    init = None
    for fr in s2c:
        try:
            pt = m_decrypt(fr)
        except Exception:
            continue
        if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("no init in", sniff)
        return
    body = init[13:]
    print("=" * 100)
    print(sniff)
    print("init total=%d body=%d  first16=%s" % (len(init), len(body), body[:16].hex()))
    seed_be = int.from_bytes(body[0:4], "big")
    print("first4 BE = 0x%08X = %d  (as signed int32 = %d)"
          % (seed_be, seed_be, to_s32(seed_be)))
    print("uid = %d (0x%08X)" % (uid, uid))
    print("recovered key = %r" % recovered_key)
    cands = {}
    for name, seed in [
        ("be_u32", seed_be),
        ("be_s32", to_s32(seed_be)),
        ("le_u32", int.from_bytes(body[0:4], "little")),
        ("le_s32", to_s32(int.from_bytes(body[0:4], "little"))),
    ]:
        for uname, u in [("uid", uid), ("0", 0)]:
            x = to_s32(seed) ^ to_s32(u)
            h = md5_dec(x)
            cands["%s^%s  x=%d md5[:10]=%s md5=%s" % (name, uname, x, h[:10], h)] = h[:10]
    for desc, k10 in cands.items():
        mark = ""
        if k10 == recovered_key:
            mark = "  <<< EXACT"
        elif k10 in recovered_key or recovered_key.startswith(k10):
            mark = "  <<< prefix"
        print("  %-70s %s" % (desc, mark))
    # 若恢复 key 是旋转，尝试旋转匹配
    print("  旋转匹配：")
    for rot in range(len(recovered_key)):
        rk = recovered_key[rot:] + recovered_key[:rot]
        for desc, k10 in cands.items():
            if rk.startswith(k10) or k10.startswith(rk):
                print("    %s  vs cand %s (rot %d)" % (rk, k10, rot))


if __name__ == "__main__":
    check(r"C:\pktcap\client\sessions\session_20261121_201240\sniff.txt",
          919067599, "53bd3bdebc2")
    check(r"C:\pktcap\client\sessions\session_20261121_201832\sniff.txt",
          919067599, "5fda48fc985")
