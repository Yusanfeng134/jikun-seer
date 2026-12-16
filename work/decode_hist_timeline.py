# -*- coding: utf-8 -*-
"""带时间戳解码历史抓包中某个游戏连接的完整帧时间线。

用法: python decode_hist_timeline.py <capture.txt> <port>
输出: work/hist_timeline_<port>.txt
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


def main():
    path = sys.argv[1]
    port = sys.argv[2]
    pkts = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = RX.search(line)
        if not m:
            continue
        ts, d, ip1, p1, ip2, p2, n, hx = m.groups()
        if port not in (p1, p2):
            continue
        local_first = ip1.startswith("192.168.")
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        pkts.append((ts, "C2S" if local_first else "S2C", data))
    print("packets", len(pkts))
    if not pkts:
        return 1

    # 重组帧并记录时间
    bufs = {"C2S": bytearray(), "S2C": bytearray()}
    off = {"C2S": 0, "S2C": 0}
    fl = {"C2S": [], "S2C": []}
    for ts, d, data in pkts:
        bufs[d] += data
        o = off[d]
        while o + 4 <= len(bufs[d]):
            ln = int.from_bytes(bufs[d][o:o + 4], "big")
            if not (17 <= ln <= 8 * 1024 * 1024) or o + ln > len(bufs[d]):
                break
            fl[d].append((ts, bytes(bufs[d][o:o + ln])))
            o += ln
        off[d] = o

    # 登录响应（固定 key）
    init = None
    for ts, fr in fl["S2C"]:
        try:
            info = fc.unpack_frame(fr, fc.KEY)
        except Exception:
            continue
        if info.get("cmd") == 1001 and len(info.get("body") or b"") > 1000:
            init = info
            break
    if not init:
        print("no init")
        return 2
    ib = init["body"]
    uid = int.from_bytes(ib[:4], "big")
    seed = int.from_bytes(ib[-4:], "big")
    skey = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    print("uid", uid, "init", len(ib), "key", skey)

    rows = []
    for d in ("C2S", "S2C"):
        for ts, fr in fl[d]:
            try:
                info = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            rows.append((ts, d, int(info.get("cmd") or 0),
                         len(info.get("body") or b""), (info.get("body") or b"").hex()))
    rows.sort(key=lambda r: r[0])
    out = []
    for ts, d, cmd, ln, hx in rows:
        out.append("%s %s %-6d len=%-4d %s" % (ts, d, cmd, ln, hx[:160]))
    o = r"E:\seer研究室\work\hist_timeline_%s.txt" % port
    open(o, "w", encoding="utf-8").write("\n".join(out))
    print("written", o, len(out))
    # 打印首个 45137 前后 40 行
    idx = [i for i, r in enumerate(rows) if r[2] == 45137]
    print("45137 indexes", idx[:5])
    if idx:
        i0 = idx[0]
        for r in rows[max(0, i0 - 30):i0 + 60]:
            print("%s %s %-6d len=%-4d %s" % (r[0], r[1], r[2], r[3], r[4][:110]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
