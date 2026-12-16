"""从抓包里提取"进巅峰前的初始化帧序列"到 JSON，供自建客户端补发。"""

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
CAP = r"C:\pkttail\old_segs"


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

    best = None
    for key, pkts in flows.items():
        buf = b"".join(p for _s, p in sorted(pkts))
        frames, _t = split_frames(buf)
        cmds = [c for (_o, _t2, _v, c, _k) in frames]
        if 45137 in cmds and 2405 in cmds:
            best = (key, buf, frames)
            break
    if not best:
        print("没找到含 45137 的会话")
        return 1

    key, buf, frames = best
    seq = []
    for (off, total, _v, cmd, _chk) in frames:
        if cmd == 45137:
            break
        body = buf[off + 17:off + total]
        seq.append({"cmd": cmd, "body": binascii.hexlify(body).decode()})
    json.dump(seq, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("会话 %s:%d，提取初始化帧 %d 个 -> %s" % (key[0], key[1], len(seq), OUT))
    print("命令序列:", [s["cmd"] for s in seq][:40])
    return 0


if __name__ == "__main__":
    sys.exit(main())
