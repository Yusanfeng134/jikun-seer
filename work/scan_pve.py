# -*- coding: utf-8 -*-
"""扫描所有抓包，查找 PVE/其他类型战斗命令（2408 打野生怪 / 2411 挑战boss 等）。"""
import glob
import hashlib
import os
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
import flash_crypto  # noqa: E402

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")
DEFAULT = flash_crypto.KEY
WANT = {2408, 2409, 2411, 2412, 2414, 2415, 2421, 2427, 2504, 2505, 2506, 2404, 2405, 2407, 9414, 2441}


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def parse(path):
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


def scan(path):
    recs = parse(path)
    if not recs:
        return None
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    out = []
    for ck, rs in conns.items():
        # 分方向拼流
        streams = {}
        for r in rs:
            streams.setdefault(r[1], bytearray()).extend(r[6])
        s2c = bytes(streams.get("S2C", b""))
        c2s = bytes(streams.get("C2S", b""))
        if s2c.startswith(b"<policy-file-request/>"):
            s2c = s2c[23:]
        if c2s.startswith(b"<policy-file-request/>"):
            c2s = c2s[23:]

        def split(b):
            fr = []
            pos = 0
            while pos + 4 <= len(b):
                L = int.from_bytes(b[pos:pos + 4], "big")
                if not (5 <= L <= 8 * 1024 * 1024) or pos + L > len(b):
                    break
                fr.append(b[pos + 4:pos + L])
                pos += L
            return fr

        s2cf = split(s2c)
        c2sf = split(c2s)
        init = None
        for fr in s2cf:
            try:
                pt = flash_crypto.m_decrypt(fr, DEFAULT)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001 and len(pt) > 1000:
                init = pt
                break
        if init is None:
            continue
        body = init[13:]
        uid = int.from_bytes(body[0:4], "big")
        seed = int.from_bytes(body[-4:], "big")
        key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
        # 解码两方向
        hits = {}
        for direction, frames in (("S2C", s2cf), ("C2S", c2sf)):
            for fr in frames:
                try:
                    pt = flash_crypto.m_decrypt(fr, key)
                except Exception:
                    continue
                if len(pt) < 13:
                    continue
                cmd = int.from_bytes(pt[1:5], "big")
                g_uid = int.from_bytes(pt[5:9], "big")
                if g_uid == uid and 0 < cmd < 200000:
                    if cmd in WANT:
                        hits.setdefault(cmd, 0)
                        hits[cmd] += 1
                        if cmd in (2408, 2409, 2411, 2412, 2414, 2415, 2421, 2427):
                            out.append({"cmd": cmd, "dir": direction,
                                        "body": pt[13:].hex()})
        if out:
            return {"uid": uid, "key": key.decode(), "hits": hits, "samples": out[:10]}
    return None


def main():
    files = []
    for pat in (r"C:\pktcap\capture*\sniff_*.txt", r"C:\pktcap\capture*\*\sniff_*.txt",
                r"C:\pktcap\capture_real_login\sniff_*.txt"):
        files += glob.glob(pat)
    files = sorted(set(files))
    print("files:", len(files))
    pve = []
    for i, f in enumerate(files):
        try:
            r = scan(f)
        except Exception as e:
            continue
        if r:
            if any(c in r["hits"] for c in (2408, 2409, 2411, 2412, 2414, 2415, 2421, 2427)):
                pve.append((f, r))
                print("★ PVE?", os.path.basename(f), r["uid"], r["hits"])
                for s in r["samples"][:6]:
                    print("    %s %d body=%s" % (s["dir"], s["cmd"], s["body"][:80]))
    print("\n有 PVE 战斗命令的抓包:", len(pve))


if __name__ == "__main__":
    main()
