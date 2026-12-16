"""离线中继模拟器 v2：用已录制的全双工抓包复现"改写 + 校验字链"，不需要真打。

要点：
  * **按 TCP 四元组分别维护链**（抓包里会有多次重连，混在一起必然不自洽）
  * 用 TCP 序号检测**抓包空洞**（空洞处链会断，属于采集问题不是代码问题）
  * 模拟"分叉"后每个 C2S 帧都必须重算校验字，统计**修不了**的情况：
      - 帧头不在本包内（跨包）→ 无法回改
      - 整包没有完整帧 → 无法处理

用法：
    python sim_relay.py <capture_dir>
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
from relay_checksum import next_checksum, split_frames              # noqa: E402
from seerproto import commands                                     # noqa: E402

WEB = {80, 443, 8080, 8443}


def packets(capture_dir: str):
    """按抓包顺序产出 (四元组, 方向, seq, 载荷)。"""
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
            if not payload or sport in WEB or dport in WEB:
                continue
            key = (src, sport, dst, dport)
            mark = (key, seq, len(payload))
            if mark in seen:      # pktmon 多层重复抓同一包，必须去重
                continue
            seen.add(mark)
            yield key, ("C" if src in myips else "S"), seq, payload


class Conn:
    def __init__(self):
        self.state = None
        self.carry = b""
        self.last_end = None      # 期望的下一个序号
        self.stats = collections.Counter()
        self.fails = []
        self.frame_no = 0


def main(argv=None) -> int:
    argv = argv or sys.argv
    d = argv[1] if len(argv) > 1 else os.path.join(
        os.path.dirname(_HERE), os.pardir, "capture", "live-2131")
    print("抓包目录:", os.path.abspath(d))

    conns = {}
    order = []
    for key, direction, seq, payload in packets(d):
        if key not in conns:
            conns[key] = Conn()
            order.append(key)
        c = conns[key]
        if direction != "C":
            c.stats["s2c"] += 1
            continue
        c.stats["c2s"] += 1
        # 空洞检测
        if c.last_end is not None and seq != c.last_end:
            c.stats["gap"] += 1
            c.state = None          # 断链，重新播种
            c.carry = b""
        c.last_end = seq + len(payload)

        buf = c.carry + payload
        base = len(c.carry)
        frames, tail = split_frames(buf)
        c.carry = tail if len(tail) <= 65536 else b""
        if not frames:
            c.stats["no_frame"] += 1
            continue
        for (off, total, _ver, cmd, chk) in frames:
            c.frame_no += 1
            if cmd <= 1000:
                c.stats["skip_small"] += 1
                continue
            body = buf[off + 17:off + total]
            if c.state is None:
                c.state = chk
                c.stats["seed"] += 1
                continue
            expect = next_checksum(c.state, cmd, body)
            if expect == chk:
                c.stats["match"] += 1
            else:
                c.stats["mismatch"] += 1
                if len(c.fails) < 3:
                    c.fails.append((c.frame_no, cmd, commands.name_of(cmd) or "?",
                                    len(body), c.state, chk, expect))
            # 模拟分叉：本帧校验字需要被替换成 expect
            start = off - base
            if start < 0 or start + total > len(payload):
                c.stats["unfixable"] += 1
            else:
                c.stats["fixable"] += 1
            c.state = chk          # 用真实值继续（评估原始链）

    print("\n连接数:", len(order))
    grand = collections.Counter()
    for key in order:
        c = conns[key]
        total = c.stats["match"] + c.stats["mismatch"]
        if not total and c.stats["c2s"] == 0:
            continue
        print("\n连接 %s:%d -> %s:%d" % key)
        print("  C2S 包 %-5d 帧 %-5d 空洞 %-3d 无完整帧包 %-3d"
              % (c.stats["c2s"], c.frame_no, c.stats["gap"], c.stats["no_frame"]))
        if total:
            print("  原始链自洽: %d/%d = %.2f%%   (不匹配样本 %s)"
                  % (c.stats["match"], total, c.stats["match"] * 100.0 / total,
                     c.fails[:1] if c.fails else "-"))
        print("  分叉后可修 %d / 修不了 %d"
              % (c.stats["fixable"], c.stats["unfixable"]))
        for k in ("c2s", "frame_no", "gap", "no_frame", "match", "mismatch",
                  "fixable", "unfixable", "seed"):
            grand[k] += c.stats[k]
    print("\n合计:", dict(grand))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
