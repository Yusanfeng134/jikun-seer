# -*- coding: utf-8 -*-
"""分析 TMF 登录交换（8002/3452/1001 init），寻找会话密钥来源。

数据源：C:\\pktcap\\capture_real_login\\sniff_*.txt（真实客户端抓包）
以及 C:\\pktcap\\client\\sessions\\*\\sniff.txt（自有客户端只读会话）
"""
import glob
import io
import json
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
        t, d, sip, sp, dip, dp, ln_, hx = m.groups()
        if not hx:
            continue
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        recs.append((t, d, sip, int(sp), dip, int(dp), data))
    return recs


def split_frames(b, skip_policy=True):
    if skip_policy and b.startswith(b"<policy-file-request/>"):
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
    return bytes(((t[i + 1] << 3) & 0xFF) | (t[i] >> 5) for i in range(m - 1))


def dec(u, k):
    return bytes(u[i] ^ k[i % len(k)] for i in range(len(u)))


KNOWN = {0: 0x2d, 1: 0x3e, 2: 0x00, 3: 0x00, 6: 0x36, 7: 0xc7, 8: 0xdb, 9: 0xcf}
ALPHA = "0123456789abcdef"


def recover_key(frames18):
    """用三会话同款方法恢复 key（返回 bytes 或 None）。"""
    for o in range(18):
        u0 = undiff(frames18[0], o)
        cand = {}
        ok = True
        for p, v in KNOWN.items():
            c = u0[p] ^ v
            if c not in [ord(x) for x in ALPHA]:
                ok = False
                break
            cand[p] = c
        if not ok:
            continue
        for b in frames18[1:6]:
            u = undiff(b, o)
            if any((u[p] ^ cand[p]) != v for p, v in KNOWN.items()):
                ok = False
                break
        if not ok:
            continue
        # 补 2 个未知字节
        k0 = [0] * 11
        for p, v in cand.items():
            k0[p] = v
        unk = [i for i in range(11) if i not in cand]
        best = None
        for c1 in range(16):
            for c2 in range(16):
                k = list(k0)
                k[unk[0]] = ord(ALPHA[c1])
                k[unk[1]] = ord(ALPHA[c2])
                kk = bytes(k)
                serials = set()
                good = 0
                for b in frames18:
                    pt = dec(undiff(b, o), kk)
                    if pt[:2] == b"\x2d\x3e" and int.from_bytes(pt[6:10], "big") == 0x36C7DBCF:
                        good += 1
                        serials.add(pt[10:14])
                if good >= max(1, int(len(frames18) * 0.8)):
                    cand2 = (len(serials) == 1, good, kk)
                    if best is None or cand2[:2] > best[:2]:
                        best = cand2
        if best:
            return best[2], o
    return None, None


def analyze(path, show=True):
    recs = load_recs(path)
    if not recs:
        return None
    # 找登录帧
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
    s2c_raw = split_frames(bytes(bufs.get("S2C", b"")))
    c2s_raw = split_frames(bytes(bufs.get("C2S", b"")))
    # 分离 TMF 帧与游戏层帧
    tmf_frames = []
    game_frames = []
    for fr in s2c_raw:
        try:
            pt = m_decrypt(fr)
        except Exception:
            pt = b""
        if len(pt) >= 13 and pt[0] in (0x3E, 0x31):
            tmf_frames.append((fr, pt))
        else:
            game_frames.append(fr)
    out = {"path": path, "tmf": [], "key": None, "off": None, "init": None, "init_body": None}
    for fr, pt in tmf_frames:
        cmd = int.from_bytes(pt[1:5], "big")
        uid = int.from_bytes(pt[5:9], "big")
        ck = int.from_bytes(pt[9:13], "big")
        body = pt[13:]
        out["tmf"].append({"cmd": cmd, "uid": uid, "ck": ck, "bodylen": len(body),
                           "body": body.hex()})
        if cmd == 1001 and pt[0] == 0x3E and len(body) > 1000:
            out["init"] = pt
            out["init_body"] = body
    g18 = [b for b in game_frames if len(b) == 18]
    if g18:
        key, off = recover_key(g18)
        out["key"] = key.hex() if key else None
        out["off"] = off
    if show:
        print("=" * 100)
        print(path)
        print("login: %s:%d -> %s:%d" % (sip, sp, dip, dp))
        print("S2C frames: %d (TMF %d, game %d), C2S frames: %d"
              % (len(s2c_raw), len(tmf_frames), len(game_frames), len(c2s_raw)))
        print("key: %s  off: %s" % (out["key"], out["off"]))
        for x in out["tmf"]:
            print("  TMF S2C cmd=%-6d uid=%-10d ck=%-6d body=%-6d %s"
                  % (x["cmd"], x["uid"], x["ck"], x["bodylen"],
                     x["body"][:64]))
        if out["init_body"] is not None:
            b = out["init_body"]
            print("  init body %d bytes" % len(b))
            print("  init head: %s" % b[:96].hex())
            # 可打印 ASCII 串
            runs = re.findall(rb"[\x20-\x7e]{4,}", b)
            print("  ASCII runs (%d):" % len(runs))
            for r in runs[:40]:
                print("    %r" % r)
    return out


def main():
    pats = []
    pats += sorted(glob.glob(r"C:\pktcap\capture_real_login\sniff_*.txt"))
    pats += sorted(glob.glob(r"C:\pktcap\client\sessions\*\sniff.txt"))
    files = sys.argv[1:] or pats[-12:]
    results = []
    for f in files:
        try:
            r = analyze(f)
        except Exception as e:
            print("ERR %s: %s" % (f, e))
            continue
        if r:
            results.append(r)
    json.dump(results, open(r"E:\seer研究室\work\init_analysis.json", "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nsaved %d results -> E:\\seer研究室\\work\\init_analysis.json" % len(results))


if __name__ == "__main__":
    main()
