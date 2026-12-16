# -*- coding: utf-8 -*-
"""用 v14 恢复出的 11 字符密钥 + 对应会话的 1001 init body 验证 MD5 派生假设。

对每个 4 元组连接：
  - 找 C2S TMF 1001 登录帧 → 服务器地址
  - 找 S2C TMF 1001 响应 → init body
  - 与 v14 恢复的 key 配对（按服务器地址）
  - 在 init body 所有偏移扫描:
        md5(str(int32(seed) ^ int32(uid)))[:k]  == key[:k]  (k=10,11)
    以及旋转/大小端/无 xor 变体
"""
import json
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


def analyze_capture(path, v14json):
    recs = load_recs(path)
    # 按连接分组
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        key = (a, b) if a < b else (b, a)
        conns.setdefault(key, []).append(r)
    # v14: list of sessions
    v14 = json.load(open(v14json, encoding="utf-8"))
    keymap = {}
    for s in v14.get("sessions", []):
        k = s.get("key")
        srv = s.get("server")
        if k and srv:
            keymap.setdefault(srv, k)
    print("capture:", path)
    print("v14 keys:", {k: bytes.fromhex(v).decode("latin-1") for k, v in keymap.items()})
    for ck, rs in conns.items():
        (sip, sp), (dip, dp) = ck
        # 只分析 C2S 方向含登录帧的连接
        c2s = [r for r in rs if r[1] == "C2S"]
        s2c = [r for r in rs if r[1] == "S2C"]
        if not c2s or not s2c:
            continue
        c2s_buf = bytearray()
        for r in c2s:
            c2s_buf += r[6]
        s2c_buf = bytearray()
        for r in s2c:
            s2c_buf += r[6]
        c2s_fr = split_frames(bytes(c2s_buf))
        s2c_fr = split_frames(bytes(s2c_buf))
        login_ok = False
        for fr in c2s_fr:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login_ok = True
                break
        if not login_ok:
            continue
        init_body = None
        for fr in s2c_fr:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001:
                init_body = pt[13:]
                break
        if not init_body:
            continue
        server = "%s:%d" % (dip, dp)
        if server not in keymap:
            # 可能是反向：尝试另一个方向
            server = "%s:%d" % (sip, sp)
        keyhex = keymap.get(server)
        print("\n--- conn %s -> %s  init_body=%d  key=%s" % (
            "%s:%d" % (sip, sp), server, len(init_body),
            bytes.fromhex(keyhex).decode("latin-1") if keyhex else None))
        if not keyhex:
            continue
        key = bytes.fromhex(keyhex).decode("latin-1")
        uid = int.from_bytes(init_body[0:4], "big")
        scan(init_body, uid, key)


def scan(body, uid, key, maxshow=8):
    n = len(body)
    findings = []
    for p in range(0, n - 3):
        seed_be = int.from_bytes(body[p:p + 4], "big")
        seed_le = int.from_bytes(body[p:p + 4], "little")
        for tag, seed in (("be", seed_be), ("le", seed_le)):
            for vtag, x in (
                ("xor_s32", s32(s32(seed) ^ s32(uid))),
                ("xor_u32", (seed ^ uid) & 0xFFFFFFFF),
                ("plain_s32", s32(seed)),
                ("plain_u32", seed),
            ):
                md5 = hashlib.md5(str(x).encode()).hexdigest()
                for klen in (10, 11, 12):
                    cand = md5[:klen]
                    if key.startswith(cand):
                        findings.append((p, tag, vtag, klen, cand, "prefix"))
                    elif cand == key:
                        findings.append((p, tag, vtag, klen, cand, "exact"))
    if findings:
        for f in findings:
            print("  ★ MATCH off=%-5d %s %s len=%d md5=%s (%s)" % f)
    else:
        print("  ❌ no md5 match (uid=%d)" % uid)


if __name__ == "__main__":
    analyze_capture(r"C:\pktcap\capture_real_login\sniff_20261122_141511.txt",
                    r"E:\seer研究室\work\v14_141511.json")
