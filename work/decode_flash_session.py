# -*- coding: utf-8 -*-
"""解码 capture_flash.py 抓到的雷小伊 Flash 会话（TMF 协议）。

用法: python decode_flash_session.py <capture.txt>
输出: 每条游戏连接的首帧/登录响应/会话密钥/帧命令时间线
"""
import hashlib
import re
import sys
from collections import defaultdict

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

LINE_RX = re.compile(
    r"\[(\d\d:\d\d:\d\d\.\d+)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:->|→)\s*([\d\.]+):(\d+)\s*\|\s*(\d+)\s*\|\s*([0-9a-fA-F]+)")

SEER_IP_PREFIX = ("101.", "111.", "124.", "119.", "121.", "140.143.", "162.62.",
                  "175.24", "150.158.", "114.132.", "106.52.", "43.140.", "1.12.")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def is_seer_ip(ip):
    return any(ip.startswith(p) for p in SEER_IP_PREFIX)


def load(path, max_conns=40):
    conns = {}
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = LINE_RX.search(line)
        if not m:
            continue
        ts, d, ip1, p1, ip2, p2, n, hx = m.groups()
        if not (is_seer_ip(ip1) or is_seer_ip(ip2)):
            continue
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        # 以本地为客户端：判断哪边是本地（192.168. / 127.）
        local_first = ip1.startswith("192.168.") or ip1.startswith("10.") or ip1.startswith("172.")
        key = (ip1, p1, ip2, p2) if local_first else (ip2, p2, ip1, p1)
        c = conns.setdefault(key, {"c2s": bytearray(), "s2c": bytearray(), "t": []})
        c["t"].append((ts, "C2S" if local_first else "S2C", len(data)))
        if local_first:
            c["c2s"] += data
        else:
            c["s2c"] += data
    return conns


def split_frames(buf):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (17 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        out.append(bytes(buf[i:i + ln]))
        i += ln
    return out


def decode_frames(frames, key):
    out = []
    for fr in frames:
        try:
            info = fc.unpack_frame(fr, key)
        except Exception:
            continue
        if info.get("ver") not in (0x31, 0x3E):
            continue
        out.append((info["ver"], info["cmd"], info["uid"], len(info["body"]), info["body"]))
    return out


def try_session(conn):
    """尝试解出会话：返回 (frames_timeline, session_key, uid)。"""
    c2s_fr = split_frames(conn["c2s"])
    s2c_fr = split_frames(conn["s2c"])
    # 找 C2S 1001（固定 KEY）
    c2s_plain = decode_frames(c2s_fr, fc.KEY)
    s2c_plain = decode_frames(s2c_fr, fc.KEY)
    has_login = any(cmd == 1001 for _, cmd, _, _, _ in c2s_plain)
    if not has_login:
        return None
    # 找 S2C 1001 初始化（body>=100 且首4字节 uid、末4字节 seed）
    init = None
    for ver, cmd, uid, ln, body in s2c_plain:
        if cmd == 1001 and ln >= 100:
            init = (uid, ln, body)
            break
    if not init:
        return None
    uid, ln, body = init
    u = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    x = s32(s32(seed) ^ s32(u))
    skey = hashlib.md5(str(x).encode()).hexdigest()[:10].encode()
    # 用会话密钥重新解 C2S/S2C（含登录帧可能解不开，忽略）
    tl = []
    for ver, cmd, u2, ln2, b2 in decode_frames(c2s_fr, skey):
        tl.append(("C2S", cmd, ln2, b2))
    for ver, cmd, u2, ln2, b2 in decode_frames(s2c_fr, skey):
        tl.append(("S2C", cmd, ln2, b2))
    return {"uid": u, "init_len": ln, "key": skey, "n_c2s": len(c2s_fr),
            "n_s2c": len(s2c_fr), "frames": tl,
            "c2s_plain": c2s_plain, "s2c_plain": s2c_plain}


def main():
    path = sys.argv[1]
    conns = load(path)
    print("seer 连接数:", len(conns))
    cands = []
    for k, c in conns.items():
        if not c["c2s"]:
            continue
        cands.append((len(c["c2s"]) + len(c["s2c"]), k, c))
    cands.sort(reverse=True, key=lambda x: x[0])
    for total, k, c in cands[:8]:
        print("  conn", k, "c2s=%d s2c=%d" % (len(c["c2s"]), len(c["s2c"])))
    for total, k, c in cands:
        r = try_session(c)
        if not r:
            continue
        print("\n" + "=" * 72)
        print("✅ 会话连接:", k)
        print("uid=%d init=%dB key=%r c2s帧=%d s2c帧=%d"
              % (r["uid"], r["init_len"], r["key"], r["n_c2s"], r["n_s2c"]))
        print("--- 明文(固定KEY) C2S 前几帧 ---")
        for ver, cmd, uid, ln, body in r["c2s_plain"][:5]:
            print("   C2S cmd=%-6d uid=%-10d len=%d" % (cmd, uid, ln))
        print("--- 会话帧时间线(cmd) ---")
        cnt = {}
        for d, cmd, ln, body in r["frames"]:
            cnt[(d, cmd)] = cnt.get((d, cmd), 0) + 1
        for (d, cmd), n in sorted(cnt.items(), key=lambda kv: -kv[1])[:40]:
            print("   %s cmd=%-6d x%d" % (d, cmd, n))
        # 打印所有 45xxx / 25xx / 42xxx 相关帧体（前 20 个）
        shown = 0
        for d, cmd, ln, body in r["frames"]:
            if cmd >= 25000 or cmd in (2401, 2404, 2501, 2502, 2503, 2504, 2505, 2506):
                print("   %s cmd=%-6d len=%-4d body=%s" % (d, cmd, ln, body.hex()[:120]))
                shown += 1
                if shown >= 30:
                    break
        # 只解第一个会话即可（可能有多个连接）
        return 0
    print("未找到可解会话")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
