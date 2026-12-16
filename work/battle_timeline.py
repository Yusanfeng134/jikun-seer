# -*- coding: utf-8 -*-
"""从抓包提取「登录后完整帧时间线」（正确 TMF 模型 + 派生密钥）。

输出：JSON（每连接：server/uid/seed/key/init_ck/frames[{t,dir,cmd,uid,ck,body}]）
以及可读的紧凑时间线。

用法：
  python battle_timeline.py <sniff> [out.json] [--battle]
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
import flash_crypto  # noqa: E402

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")
DEFAULT = flash_crypto.KEY
BATTLE_CMDS = {45137, 45139, 45141, 45143, 45144, 2401, 2404, 2405, 2406, 2407,
               2504, 2505, 2506, 2595, 47341, 47136, 41635, 45341}


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def ts_seconds(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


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


def frame_stream(recs, direction):
    """把某方向的数据按记录顺序拼流，返回 [(abs_time, frame_bytes)]，含初始 "<policy..." 跳过。"""
    buf = bytearray()
    bounds = []
    for r in recs:
        if r[1] != direction:
            continue
        start = len(buf)
        buf += r[6]
        bounds.append((start, len(buf), r[0]))
    data = bytes(buf)
    out = []
    pos = 0
    if data.startswith(b"<policy-file-request/>"):
        pos = 23
    while pos + 4 <= len(data):
        L = int.from_bytes(data[pos:pos + 4], "big")
        if not (5 <= L <= 8 * 1024 * 1024) or pos + L > len(data):
            break
        t = None
        for s, e, tt in bounds:
            if s <= pos < e:
                t = tt
                break
        out.append((t, data[pos:pos + L]))
        pos += L
    return out


def derive_key(init_body):
    uid = int.from_bytes(init_body[0:4], "big")
    seed = int.from_bytes(init_body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10]
    return uid, seed, key.encode()


def analyze(path):
    recs = load(path)
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    results = []
    for ck, rs in conns.items():
        rs.sort(key=lambda x: x[0])
        c2s = frame_stream(rs, "C2S")
        s2c = frame_stream(rs, "S2C")
        # 找登录帧
        login_t = c2s[0][0] if c2s else None
        init = None
        for t, fr in s2c:
            try:
                pt = flash_crypto.m_decrypt(fr[4:], DEFAULT)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001 and len(pt) > 1000:
                init = (t, pt)
                break
        if not init:
            continue
        it, ipt = init
        body = ipt[13:]
        uid, seed, key = derive_key(body)
        init_ck = int.from_bytes(ipt[9:13], "big")
        # 服务器地址：端口 1200-3400 一侧
        (ip1, p1), (ip2, p2) = ck
        server = "%s:%d" % ((ip1, p1) if 1200 <= p1 <= 3400 else (ip2, p2))
        # 解码所有帧
        frames = []
        for direction, stream in (("C2S", c2s), ("S2C", s2c)):
            for t, fr in stream:
                try:
                    pt = flash_crypto.m_decrypt(fr[4:], DEFAULT)
                    if len(pt) >= 13 and pt[0] in (0x31, 0x3E):
                        k = DEFAULT
                        ver_ok = True
                    else:
                        raise ValueError
                except Exception:
                    try:
                        pt = flash_crypto.m_decrypt(fr[4:], key)
                    except Exception:
                        continue
                    k = key
                    ver_ok = False
                if len(pt) < 13:
                    continue
                cmd = int.from_bytes(pt[1:5], "big")
                g_uid = int.from_bytes(pt[5:9], "big")
                g_ck = int.from_bytes(pt[9:13], "big")
                # 判定是否会话密钥帧：uid==登录uid 且 cmd 合理
                is_session = (g_uid == uid and 0 < cmd < 100000)
                frames.append({
                    "t": round((t - it) if t is not None else 0.0, 3),
                    "dir": direction,
                    "cmd": cmd,
                    "uid": g_uid,
                    "ck": g_ck,
                    "key_phase": 2 if (k is key and is_session) else 1,
                    "body": pt[13:].hex(),
                })
        frames.sort(key=lambda x: (x["t"], 0 if x["dir"] == "C2S" else 1))
        results.append({
            "source": path, "server": server, "uid": uid, "seed": "0x%08X" % seed,
            "key": key.decode(), "init_ck": init_ck, "init_body": len(body),
            "login_t": login_t, "init_t": round(it - (login_t or it), 3),
            "frames": frames,
        })
    return results


def show(res, battle_only=False, maxlen=200):
    print("=" * 110)
    print("%s  server=%s uid=%d init_body=%d key=%s init_ck=0x%X"
          % (os.path.basename(res["source"]), res["server"], res["uid"],
             res["init_body"], res["key"], res["init_ck"]))
    n = 0
    for f in res["frames"]:
        if f["key_phase"] != 2:
            continue
        if battle_only and f["cmd"] not in BATTLE_CMDS:
            continue
        n += 1
        if n > maxlen:
            print("  …")
            break
        print("  %8.3fs %-3s cmd=%-6d uid=%-10d ck=0x%08X body=%s"
              % (f["t"], f["dir"], f["cmd"], f["uid"], f["ck"], f["body"][:56]))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    path = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else None
    battle_only = "--battle" in sys.argv
    results = analyze(path)
    for r in results:
        show(r, battle_only=battle_only)
    if out:
        json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\nsaved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
