# -*- coding: utf-8 -*-
"""从抓包里提取雷小伊 Flash 会话的完整帧时间线（按时间排序，含 body）。

用法: python extract_flash_timeline.py <capture.txt> [port]
输出: E:\seer研究室\work\flash_timeline.txt
"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

LINE_RX = re.compile(
    r"\[(\d\d:\d\d:\d\d\.\d+)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:->|→)\s*([\d\.]+):(\d+)\s*\|\s*(\d+)\s*\|\s*([0-9a-fA-F]+)")

OUT = r"E:\seer研究室\work\flash_timeline.txt"


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def local_is_first(ip):
    return ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172.")


def main():
    path = sys.argv[1]
    port = sys.argv[2] if len(sys.argv) > 2 else "1248"
    pkts = []  # (ts, "C2S"/"S2C", payload)
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = LINE_RX.search(line)
        if not m:
            continue
        ts, d, ip1, p1, ip2, p2, n, hx = m.groups()
        if port not in (p1, p2):
            continue
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        c2s = local_is_first(ip1)
        pkts.append((ts, "C2S" if c2s else "S2C", data))
    print("packets:", len(pkts))
    if not pkts:
        return 1

    # 重组两个方向：保留完整缓冲 + 逐包切帧记录时间
    bufs = {"C2S": bytearray(), "S2C": bytearray()}
    frames = {"C2S": [], "S2C": []}
    offsets = {"C2S": 0, "S2C": 0}
    for ts, d, data in pkts:
        bufs[d] += data
        off = offsets[d]
        while off + 4 <= len(bufs[d]):
            ln = int.from_bytes(bufs[d][off:off + 4], "big")
            if not (17 <= ln <= 8 * 1024 * 1024) or off + ln > len(bufs[d]):
                break
            frames[d].append((ts, bytes(bufs[d][off:off + ln])))
            off += ln
        offsets[d] = off
    c2s_fr = [f for _, f in frames["C2S"]]
    s2c_fr = [f for _, f in frames["S2C"]]
    c2s_ts = [t for t, _ in frames["C2S"]]
    s2c_ts = [t for t, _ in frames["S2C"]]
    print("frames c2s=%d s2c=%d" % (len(c2s_fr), len(s2c_fr)))

    # 1) 找 S2C 1001 init（固定 KEY）
    init = None
    for idx, fr in enumerate(s2c_fr):
        try:
            info = fc.unpack_frame(fr, fc.KEY)
        except Exception:
            continue
        if info.get("cmd") == 1001 and len(info["body"]) >= 100 and info.get("ver") == 0x3E:
            init = (idx, info)
            break
    if not init:
        print("未找到 S2C 1001 init")
        return 2
    idx, info = init
    body = info["body"]
    u = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    x = s32(s32(seed) ^ s32(u))
    skey = hashlib.md5(str(x).encode()).hexdigest()[:10].encode()
    print("uid=%d init_len=%d key=%r" % (u, len(body), skey))

    # 2) 用会话密钥解所有帧
    rows = []
    for d, frames, times in (("C2S", c2s_fr, c2s_ts), ("S2C", s2c_fr, s2c_ts)):
        for i, fr in enumerate(frames):
            try:
                inf = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            rows.append((times[i] if i < len(times) else "", d, i, inf.get("cmd"), inf.get("body", b"")))
    rows.sort(key=lambda r: (r[0] or "", 0 if r[1] == "C2S" else 1, r[2]))

    with open(OUT, "w", encoding="utf-8") as f:
        for ts, d, i, cmd, b in rows:
            f.write("%s %s %-6s len=%-4d %s\n" % (ts, d, cmd, len(b), b.hex()))
    print("written", OUT, "rows", len(rows))

    # 3) 找关键帧（匹配/BP/战斗）
    keys = []
    for ts, d, i, cmd, b in rows:
        if cmd in (45136, 45137, 45138, 45139, 45140, 45141, 45142, 45143, 45144,
                   2401, 2402, 2403, 2404, 2501, 2502, 2503, 2504, 2505, 2506,
                   2593, 2594, 42376, 4548) or (cmd and cmd >= 45000):
            keys.append((ts, d, cmd, len(b), b.hex()[:100]))
    print("\n=== 关键帧 ===")
    for r in keys[:80]:
        print("%s %s cmd=%-6d len=%-4d %s" % r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
