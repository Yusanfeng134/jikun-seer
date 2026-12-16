"""解析重聚登录握手（101.43.19.60:1864，明文 17 字节头）并分析主服加密（1239）。

输出：
  1. 1864 连接双向帧的完整解码（cmd / uid / chk / body hex）
  2. 1239 连接：验证"前 4 字节是明文长度"，做自相关找 XOR 密钥周期
"""

from __future__ import annotations

import binascii
import collections
import glob
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames                             # noqa: E402
from seerproto import commands                                     # noqa: E402


def flows(cap, want):
    """按目标连接收集 (方向, seq, payload)，去重。"""
    myips = set(local_ips())
    out = collections.defaultdict(list)
    seen = set()
    for f in sorted(glob.glob(os.path.join(cap, "seg_*.pcapng"))):
        data = open(f, "rb").read()
        ifaces = parse_interfaces(data)
        for _ts, iface, pkt in parse_epb(data, ifaces):
            got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
            if not got:
                continue
            src, sport, dst, dport, seq, payload = got
            if not payload:
                continue
            key = ((str(dst), int(dport)) if src in myips
                   else (str(src), int(sport)))
            if key not in want:
                continue
            dirn = "C" if src in myips else "S"
            mark = (key, dirn, seq, len(payload))
            if mark in seen:
                continue
            seen.add(mark)
            out[key].append((dirn, seq, payload))
    return out


def dump_plain(key, pkts):
    print("=" * 70)
    print("明文连接 %s:%d  包数 %d" % (key[0], key[1], len(pkts)))
    for dirn in ("C", "S"):
        buf = b"".join(p for d, _s, p in pkts if d == dirn)
        frames, tail = split_frames(buf)
        print("\n%s 方向帧 %d（尾 %d 字节）" % (dirn, len(frames), len(tail)))
        for (off, total, ver, cmd, chk) in frames:
            body = buf[off + 17:off + total]
            uid = int.from_bytes(buf[off + 9:off + 13], "big")
            print("  len=%-4d flag=0x%02x cmd=%-6d uid=%-10d chk=%-10d body(%d)=%s"
                  % (total, ver, cmd, uid, chk, len(body),
                     binascii.hexlify(body[:64]).decode()))


def analyze_cipher(key, pkts):
    print("\n" + "=" * 70)
    print("加密连接 %s:%d  包数 %d" % (key[0], key[1], len(pkts)))
    ups = [p for d, _s, p in pkts if d == "C"]
    downs = [p for d, _s, p in pkts if d == "S"]
    print("上行包 %d / 下行包 %d" % (len(ups), len(downs)))

    # 1) 前 4 字节是否等于包长
    ok = sum(1 for p in ups + downs
             if len(p) >= 4 and int.from_bytes(p[:4], "big") == len(p))
    print("前4字节==包长 的比例: %d/%d" % (ok, len(ups) + len(downs)))
    for p in (ups + downs)[:5]:
        print("   len=%d  head=%s" % (len(p), binascii.hexlify(p[:12]).decode()))

    # 2) 自相关找周期（在去掉前 4 字节后）
    data = b"".join(p[4:] for p in ups + downs)
    print("密文总长 %d" % len(data))
    scores = []
    for period in (4, 8, 16, 32, 64, 128, 256, 512):
        same = sum(1 for i in range(len(data) - period)
                   if data[i] == data[i + period])
        scores.append((same / max(1, len(data) - period), period))
    for ratio, period in sorted(scores, reverse=True)[:5]:
        print("   周期 %-4d 同字节比例 %.3f" % (period, ratio))

    # 3) 各偏移上的字节是否恒定（说明该位置明文恒定 -> 可能是密钥）
    if downs:
        L = max(len(p) for p in downs)
        const = []
        for off in range(min(L, 64)):
            vals = {p[4 + off] for p in downs if len(p) > 4 + off}
            if len(vals) == 1:
                const.append((off, list(vals)[0]))
        print("下行前 64 字节中'恒定'的位置(offset,byte):", const[:20])


def main(argv=None):
    argv = argv or sys.argv
    cap = argv[1] if len(argv) > 1 else r"C:\pkttail\out"
    want = {("101.43.19.60", 1864), ("124.220.171.66", 1239)}
    data = flows(cap, want)
    for key, pkts in data.items():
        if key[1] == 1864:
            dump_plain(key, pkts)
        else:
            analyze_cipher(key, pkts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
