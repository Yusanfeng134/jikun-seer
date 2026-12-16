"""从当前抓包提取"进巅峰前的初始化查询帧序列"到 C:\\pktcap\\init_seq.json。"""

from __future__ import annotations

import binascii
import glob
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames                             # noqa: E402

OUT = r"C:\pktcap\init_seq.json"
CAP = r"C:\pkttail\out"

# 只保留只读查询类命令（安全、可重放）
SAFE = {42023, 45866, 46046, 9908, 9019, 45873, 2361, 9675, 41921, 41870,
        42457, 41884, 41882, 43706, 47343, 47342, 41868, 42494, 1016, 45793,
        47309, 45826, 47334, 47335, 47336, 3401, 3454, 4178, 46160, 43328,
        41253, 45555, 42378, 41080, 45807, 41349}


def main():
    myips = set(local_ips())
    seen = set()
    flows = {}
    for f in sorted(glob.glob(os.path.join(CAP, "seg_*.pcapng"))):
        data = open(f, "rb").read()
        try:
            ifaces = parse_interfaces(data)
        except Exception:                                # noqa: BLE001
            continue
        for _ts, iface, pkt in parse_epb(data, ifaces):
            got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
            if not got:
                continue
            src, sport, dst, dport, seq, payload = got
            if not payload or src not in myips:
                continue
            if not (1200 <= dport <= 1300):
                continue
            key = (str(dst), int(dport))
            mark = (key, seq, len(payload))
            if mark in seen:
                continue
            seen.add(mark)
            flows.setdefault(key, []).append((seq, payload))

    key = max(flows, key=lambda k: len(flows[k]))
    buf = b"".join(p for _s, p in sorted(flows[key]))
    frames, _t = split_frames(buf)
    seqs = []
    for (off, total, _v, cmd, _chk) in frames:
        if cmd not in SAFE:
            continue
        body = buf[off + 17:off + total]
        seqs.append({"cmd": cmd, "body": binascii.hexlify(body).decode()})
    json.dump(seqs, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("连接 %s:%d，提取安全初始化帧 %d 个 -> %s" % (key[0], key[1], len(seqs), OUT))
    print("命令:", [x["cmd"] for x in seqs[:40]])


if __name__ == "__main__":
    main()
