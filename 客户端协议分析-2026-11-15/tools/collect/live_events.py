"""从 pcapng 分段里提取**按抓包顺序**的协议事件（已去重）。

为什么单独抽出来：离线验证状态机、回放战报、实时驱动都要用同一套"帧序列"，
而 pcapng 里同一帧会因为抓包组件多份而重复（实测 4~6 份），必须先去重。

用法：
    from live_events import load_events
    events = load_events(r"E:\\seer研究室\\客户端协议分析-2026-11-15\\capture\\live-2131")
    # -> [("C"|"S", cmd, body), ...]  按时间顺序、相邻重复已合并
"""

from __future__ import annotations

import glob
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames  # noqa: E402

WEB_PORTS = {80, 443, 8080, 8443}


def events_from_segment(path: str, skip_web: bool = True):
    """一个分段 -> [(方向, cmd, body)]，按包出现顺序。"""
    data = open(path, "rb").read()
    ifaces = parse_interfaces(data)
    myips = set(local_ips())
    out = []
    for _ts, iface, pkt in parse_epb(data, ifaces):
        got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
        if not got:
            continue
        src, sport, dst, dport, _seq, payload = got
        if not payload:
            continue
        if skip_web and (sport in WEB_PORTS or dport in WEB_PORTS):
            continue
        direction = "C" if src in myips else "S"
        frames, _tail = split_frames(payload)
        for (off, total, _ver, cmd, _chk) in frames:
            out.append((direction, cmd, payload[off + 17:off + total]))
    return out


def dedup(events):
    """合并相邻完全相同的帧（抓包多层重复）。"""
    out = []
    for e in events:
        if out and out[-1][0] == e[0] and out[-1][1] == e[1] and out[-1][2] == e[2]:
            continue
        out.append(e)
    return out


def load_events(capture_dir: str, skip_web: bool = True):
    """整个分段目录 -> 去重后的有序事件列表。"""
    segs = sorted(glob.glob(os.path.join(capture_dir, "seg_*.pcapng")))
    raw = []
    for f in segs:
        raw += events_from_segment(f, skip_web=skip_web)
    return dedup(raw)


if __name__ == "__main__":
    import collections
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(_HERE), os.pardir, "capture", "live-2131")
    ev = load_events(d)
    print("分段目录:", d)
    print("去重后事件数:", len(ev))
    c = collections.Counter((x[0], x[1]) for x in ev)
    print("前 12 个命令:", c.most_common(12))
