"""从 pcapng 直接做时间维度分析：心跳周期、多值轮询节奏、命令间隔。

用法：
    python analyze_timing.py C:\\pktcap\\seer.pcapng
    python analyze_timing.py seer.pcapng --port 1201 --cmd 1002 --cmd 46046

为什么单独写：parse_pcapng.py 输出的是"合并后的流"，丢了每包时间戳；
时间分析需要逐包时间，所以这里直接读 pcapng。
"""

from __future__ import annotations

import argparse
import os
import socket
import statistics
import sys

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))
from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from seerproto import commands, framing  # noqa: E402


def scan_frames(payload: bytes):
    """在一个 TCP 载荷里切帧（容忍前缀与尾部半帧）。

    注意必须**命中后跳过整帧**，否则同一帧会在每个偏移上被重复计数
    （表现为"间隔 0 秒"的假象）。
    """
    out = []
    n = len(payload)
    i = 0
    while i < n - 17:
        total = int.from_bytes(payload[i:i + 4], "big")
        ok = (17 <= total <= 1_000_000
              and payload[i + 4] in (0x31, 0x3E, 0x01)
              and i + total <= n)
        if not ok:
            i += 1
            continue
        cmd = int.from_bytes(payload[i + 5:i + 9], "big")
        out.append((i, cmd, payload[i:i + total]))
        i += total
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--port", type=int, default=1201)
    ap.add_argument("--cmd", type=int, action="append",
                    help="要分析间隔的命令号（可多次）")
    ap.add_argument("--window", type=float, nargs=2, metavar=("T0", "T1"),
                    help="只打印该时间窗内的事件序列（秒，相对首帧）")
    args = ap.parse_args(argv)

    data = open(args.path, "rb").read()
    ifaces = parse_interfaces(data)
    myips = local_ips()
    cmds = args.cmd or [1002, 46046, 41228]

    events = []   # (ts, dir, cmd, frame_len)
    seen_pkts = set()
    dup = 0
    port = args.port
    for ts, iface, pkt in parse_epb(data, ifaces):
        linktype = ifaces.get(iface, LINKTYPE_ETHERNET)
        got = parse_tcp(pkt, linktype)
        if not got:
            continue
        src, sport, dst, dport, seq, payload = got
        if port not in (sport, dport):
            continue
        if not payload:
            continue
        # pktmon 会在多个组件层各抓一份同一包，用 (方向,序号,长度) 去重
        key = (src, sport, dst, dport, seq, len(payload))
        if key in seen_pkts:
            dup += 1
            continue
        seen_pkts.add(key)
        direction = "C" if src in myips else "S"
        for _, cmd, raw in scan_frames(payload):
            events.append((ts, direction, cmd, len(raw)))

    events.sort()
    if not events:
        print("没有在该端口上找到帧")
        return 2
    print("端口 %d：去重后 %d 个 TCP 包（丢弃重复 %d），识别 %d 个帧"
          % (port, len(seen_pkts), dup, len(events)))
    print("时间跨度 %.2f 秒" % ((events[-1][0] - events[0][0]) / 1e6))

    for target in cmds:
        for direction in ("C", "S"):
            ts_list = [e[0] for e in events if e[1] == direction and e[2] == target]
            if len(ts_list) < 3:
                continue
            deltas = [(b - a) / 1e6 for a, b in zip(ts_list, ts_list[1:])]
            deltas = [d for d in deltas if 0 <= d < 600]
            if not deltas:
                continue
            med = statistics.median(deltas)
            print("\n命令 %d (%s) 方向 %s: %d 次" %
                  (target, commands.name_of(target) or "?", direction, len(ts_list)))
            print("  间隔: 中位数 %.2fs  最小 %.2fs  最大 %.2fs"
                  % (med, min(deltas), max(deltas)))
            # 直方图（1s 桶）
            buckets = {}
            for d in deltas:
                b = int(d)
                buckets[b] = buckets.get(b, 0) + 1
            top = sorted(buckets.items(), key=lambda kv: -kv[1])[:6]
            print("  主要分布: %s" % ", ".join("%ds×%d" % (k, v) for k, v in top))

    # 命令出现顺序（前 25 个不同命令的首现顺序）
    first_seen = {}
    for ts, direction, cmd, _ in events:
        if cmd not in first_seen:
            first_seen[cmd] = (ts, direction)
    order = sorted(first_seen.items(), key=lambda kv: kv[1][0])
    print("\n首现顺序（前 25）:")
    t0 = events[0][0]
    for cmd, (ts, d) in order[:25]:
        print("  +%7.2fs %s %-6d %s" % ((ts - t0) / 1e6, d, cmd,
                                         commands.name_of(cmd) or "?"))

    if args.window:
        lo, hi = args.window
        print("\n=== 事件序列 [%.1f, %.1f) 秒 ===" % (lo, hi))
        for ts, direction, cmd, flen in events:
            rel = (ts - t0) / 1e6
            if lo <= rel < hi:
                print("  +%8.3fs %s %-6d %-28s len=%d"
                      % (rel, direction, cmd, commands.name_of(cmd) or "?", flen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
