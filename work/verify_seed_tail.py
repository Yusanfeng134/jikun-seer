# -*- coding: utf-8 -*-
"""独立验证 init-verify 的密钥派生结论：
  seed   = TMF S2C cmd=1001 响应 body 最后 4 字节（大端）
  userID = body 前 4 字节
  key    = MD5( str( int32(seed) ^ int32(userID) ) )[:10]
然后用该 key 解密同一连接后续所有帧，检查是否全部为合法 TMF 帧。
"""
import hashlib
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


def derive_key(body):
    seed = int.from_bytes(body[-4:], "big")
    uid = int.from_bytes(body[0:4], "big")
    x = s32(s32(seed) ^ s32(uid))
    md5 = hashlib.md5(str(x).encode()).hexdigest()
    return seed, uid, x, md5, md5[:10]


def verify_capture(path, verbose=True):
    recs = load_recs(path)
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    print("=" * 110)
    print(path)
    results = []
    for ck, rs in conns.items():
        (sip, sp), (dip, dp) = ck
        c2s_buf = bytearray()
        s2c_buf = bytearray()
        for r in rs:
            if r[1] == "C2S":
                c2s_buf += r[6]
            else:
                s2c_buf += r[6]
        c2s = split_frames(bytes(c2s_buf))
        s2c = split_frames(bytes(s2c_buf))
        # 登录帧
        login = None
        for fr in c2s:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login = pt
                break
        if not login:
            continue
        # init 响应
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
            continue
        body = init[13:]
        seed, uid, x, md5, key10 = derive_key(body)
        server = "%s:%d" % (dip, dp)
        if verbose:
            print("\n--- conn %s -> %s  init_body=%d" % ("%s:%d" % (sip, sp), server, len(body)))
            print("    userID=0x%08X seed=0x%08X x=%d md5=%s" % (uid, seed, x, md5))
            print("    KEY = %r" % key10)
        # 解密后续帧：先尝试在 init 之后所有帧
        ok = bad = 0
        lengths = {}
        sample_ok = []
        for fr in s2c:
            if fr is init:
                continue
            try:
                pt = m_decrypt(fr, key10.encode())
            except Exception:
                bad += 1
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") < 60000:
                ok += 1
                lengths[len(fr)] = lengths.get(len(fr), 0) + 1
                if len(sample_ok) < 6:
                    sample_ok.append((len(fr), int.from_bytes(pt[1:5], "big"),
                                      int.from_bytes(pt[5:9], "big"),
                                      int.from_bytes(pt[9:13], "big"), len(pt) - 13))
            else:
                bad += 1
        # C2S 帧也用该 key 解密
        c2s_ok = 0
        c2s_bad = 0
        c2s_samples = []
        for fr in c2s:
            pt = m_decrypt(fr, key10.encode())
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") < 60000:
                c2s_ok += 1
                if len(c2s_samples) < 5:
                    c2s_samples.append((len(fr), int.from_bytes(pt[1:5], "big"),
                                        int.from_bytes(pt[5:9], "big"), len(pt) - 13))
            else:
                c2s_bad += 1
        print("    S2C decode with key: ok=%d bad=%d ; C2S ok=%d bad=%d" % (ok, bad, c2s_ok, c2s_bad))
        if sample_ok:
            print("    S2C samples (wirelen, cmd, uid, result, bodylen):")
            for s in sample_ok:
                print("      ", s)
        if c2s_samples:
            print("    C2S samples (wirelen, cmd, uid, bodylen):")
            for s in c2s_samples:
                print("      ", s)
        results.append(dict(server=server, key=key10, uid=uid, seed=seed,
                            ok=ok, bad=bad, c2s_ok=c2s_ok, c2s_bad=c2s_bad))
    return results


if __name__ == "__main__":
    paths = sys.argv[1:] or [
        r"C:\pktcap\capture_real_login\sniff_20261122_162953.txt",
        r"C:\pktcap\capture_real_login\sniff_20261122_141511.txt",
    ]
    for p in paths:
        verify_capture(p)
