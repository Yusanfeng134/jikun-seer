# -*- coding: utf-8 -*-
"""解码 capture_real_login 格式的历史抓包里的真实客户端会话。

用法: python decode_hist_capture.py <capture.txt>
"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

RX = re.compile(
    r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:->|→)\s*([\d\.]+):(\d+)\s*\|\s*(\d+)\s*\|\s*([0-9a-fA-F]+)")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def frames(buf):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (17 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        out.append(bytes(buf[i:i + ln]))
        i += ln
    return out


def main():
    path = sys.argv[1]
    conns = {}
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = RX.search(line)
        if not m:
            continue
        ts, d, ip1, p1, ip2, p2, n, hx = m.groups()
        if not (ip1.startswith(("101.", "111.", "124.")) or
                ip2.startswith(("101.", "111.", "124."))):
            continue
        local_first = ip1.startswith("192.168.")
        k = (ip1, p1, ip2, p2) if local_first else (ip2, p2, ip1, p1)
        c = conns.setdefault(k, {"c2s": bytearray(), "s2c": bytearray()})
        if local_first:
            c["c2s"] += bytes.fromhex(hx)
        else:
            c["s2c"] += bytes.fromhex(hx)

    for k, c in conns.items():
        if not c["c2s"]:
            continue
        c2s = frames(c["c2s"])
        s2c = frames(c["s2c"])
        # find C2S 1001 (fixed key)
        login_body = None
        for fr in c2s:
            try:
                info = fc.unpack_frame(fr, fc.KEY)
            except Exception:
                continue
            if info.get("cmd") == 1001 and len(info.get("body") or b"") > 60:
                login_body = info["body"]
                break
        if not login_body:
            continue
        print("=" * 72)
        print("conn", k, "c2s_frames", len(c2s), "s2c_frames", len(s2c))
        print("login body(%d): %s" % (len(login_body), login_body.hex()))
        # find S2C 1001 init
        init = None
        for fr in s2c:
            try:
                info = fc.unpack_frame(fr, fc.KEY)
            except Exception:
                continue
            if info.get("cmd") == 1001 and len(info.get("body") or b"") > 1000:
                init = info
                break
        if not init:
            print("  no init (fixed key)")
            continue
        ib = init["body"]
        uid = int.from_bytes(ib[:4], "big")
        seed = int.from_bytes(ib[-4:], "big")
        x = s32(s32(seed) ^ s32(uid))
        skey = hashlib.md5(str(x).encode()).hexdigest()[:10].encode()
        print("uid=%d init=%d key=%r" % (uid, len(ib), skey))
        # decode timeline
        rows = []
        for idx, fr in enumerate(c2s):
            try:
                info = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            rows.append(("C2S", floor_cmd(info)))
        for idx, fr in enumerate(s2c):
            try:
                info = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            rows.append(("S2C", floor_cmd(info)))
        from collections import Counter
        cnt = Counter((d, cmd) for d, cmd in rows)
        print("  top cmds:", cnt.most_common(20))
        keys = [r for r in rows if r[1] in (45137, 45139, 45141, 45143, 45144)
                or (r[1] and r[1] >= 45000)]
        print("  interesting:", keys[:40])
        # 有没有 2001/2303/40001/1022 等
        for name in (40001, 1022, 2303, 2001, 46046):
            print("   cmd %d count=%d" % (name, sum(1 for _, c2 in rows if c2 == name)))


def floor_cmd(info):
    try:
        return int(info.get("cmd"))
    except Exception:
        return -1


if __name__ == "__main__":
    main()
