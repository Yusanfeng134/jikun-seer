"""分析重聚抓包：找出它的游戏连接，验证线上帧格式，导出时间线。

用法：python analyze_reju.py [capture_dir]
输出：
  1. 每条 TCP 连接：包数、字节数、协议帧命中率（用 17 字节头验证）
  2. 最像游戏协议的那条连接：命令序列时间线
  3. 登录阶段可疑帧（前 40 帧）原始 hex
"""

from __future__ import annotations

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

WEB = {80, 443, 8080, 8443}


def packets(capture_dir):
    myips = set(local_ips())
    seen = set()
    for f in sorted(glob.glob(os.path.join(capture_dir, "seg_*.pcapng"))):
        data = open(f, "rb").read()
        ifaces = parse_interfaces(data)
        for _ts, iface, pkt in parse_epb(data, ifaces):
            got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
            if not got:
                continue
            src, sport, dst, dport, seq, payload = got
            if not payload:
                continue
            key = (src, sport, dst, dport)
            mark = (key, seq, len(payload))
            if mark in seen:
                continue
            seen.add(mark)
            direction = "C" if src in myips else "S"
            yield key, direction, seq, payload


def frame_score(buf):
    """尝试用 17 字节头切帧，返回 (帧数, 命令列表)。"""
    frames, _tail = split_frames(buf)
    cmds = [c for (_o, _t, _v, c, _k) in frames]
    return len(frames), cmds


def main(argv=None):
    argv = argv or sys.argv
    cap = argv[1] if len(argv) > 1 else r"C:\pkttail\out"
    conns = collections.OrderedDict()
    for key, direction, seq, payload in packets(cap):
        c = conns.setdefault(key, {"C": bytearray(), "S": bytearray(),
                                   "npkt": 0, "bytes": 0, "seqs": []})
        c[direction].extend(payload)
        c["npkt"] += 1
        c["bytes"] += len(payload)
        c["seqs"].append((direction, seq, len(payload)))

    print("连接数:", len(conns))
    rows = []
    for key, c in conns.items():
        # 只对上行做帧识别（客户端发的）
        buf = bytes(c["C"])
        if not buf:
            continue
        n, cmds = frame_score(buf)
        rows.append((n, len(buf), key, cmds[:12]))
    rows.sort(key=lambda x: (-x[0], -x[1]))
    print("\n按'能切出的协议帧数'排序（前 8 条上行连接）:")
    for n, ln, key, cmds in rows[:8]:
        print("  %-42s 上行 %6d B  帧 %3d  前几帧:%s"
              % ("%s:%d->%s:%d" % key, ln, n,
                 [commands.name_of(c) or c for c in cmds[:6]]))

    if not rows:
        print("没有上行数据")
        return 1

    # 选帧最多的连接做时间线
    n, ln, key, _ = rows[0]
    c = conns[key]
    frames, _tail = split_frames(bytes(c["C"]))
    print("\n主连接 %s:%d->%s:%d  上行帧 %d" % (key[0], key[1], key[2], key[3], len(frames)))
    print("命令序列(前 60):")
    seq = []
    for (off, total, _v, cmd, _k) in frames[:60]:
        body = bytes(c["C"])[off + 17:off + total]
        seq.append((cmd, commands.name_of(cmd) or "?", total, body[:12].hex()))
    for cmd, name, total, head in seq:
        print("   %-6d %-24s len=%-5d %s" % (cmd, name, total, head))
    return 0


if __name__ == "__main__":
    sys.exit(main())
