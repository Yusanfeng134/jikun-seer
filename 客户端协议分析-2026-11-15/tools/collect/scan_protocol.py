"""在 capture.bin（parse_pcapng.py 输出）里搜索"赛尔号 17 字节头"特征，判定协议是否被抓到。

判据（来自静态分析）：
    [BE32 总长][1 字节 0x31][BE32 命令][BE32 userID][BE32 校验/结果]
  * 总长 ∈ [17, 8388608] 且 恰好等于后续字节数（或可连续切分）
  * 第 5 字节 == 0x31
  * 命令号出现在已知 CommandID 表里（或至少 17 位范围内合理）

用法：
    python scan_protocol.py capture.bin
    python scan_protocol.py capture.bin --min-frames 3
"""

from __future__ import annotations

import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))
from seerproto import commands, framing, header as H  # noqa: E402


def iter_chunks(path):
    with open(path, "rb") as fh:
        data = fh.read()
    pos = 0
    n = len(data)
    while pos + 13 <= n:
        ts = int.from_bytes(data[pos:pos + 8], "little")
        direction = chr(data[pos + 8])
        length = int.from_bytes(data[pos + 9:pos + 13], "big")
        pos += 13
        if length > 64 * 1024 * 1024 or pos + length > n:
            raise ValueError("记录损坏 pos=%d len=%d" % (pos, length))
        yield ts, direction, data[pos:pos + length]
        pos += length


def try_parse_stream(stream: bytes):
    """从流起点尝试按帧解析，返回 (帧数, 命令列表, 失败偏移)"""
    dec = framing.FrameDecoder()
    dec.feed(stream)
    cmds = []
    while True:
        try:
            f = dec.next_frame()
        except framing.FrameError as e:
            return len(cmds), cmds, str(e)
        if f is None:
            break
        cmds.append(f.header.cmd)
    return len(cmds), cmds, None


def scan_anywhere(stream: bytes, min_hits: int = 3):
    """不要求流从帧边界开始：滑动搜索 0x31@+4 + 合法长度 的候选。"""
    hits = 0
    cmds = []
    n = len(stream)
    for i in range(0, n - 17):
        if stream[i + 4] != 0x31:
            continue
        total = int.from_bytes(stream[i:i + 4], "big")
        if total < H.HEAD_LEN or total > 8388608:
            continue
        if i + total > n:
            continue
        cmd = int.from_bytes(stream[i + 5:i + 9], "big")
        hits += 1
        cmds.append(cmd)
        if hits >= min_hits * 50:
            break
    return hits, cmds


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--min-frames", type=int, default=3)
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args(argv)

    known = set(commands.BY_VALUE)
    total_chunks = 0
    strong = []      # 从流起点就能连续切分的
    weak = []        # 滑动能命中特征但不确定边界的

    for ts, direction, stream in iter_chunks(args.path):
        total_chunks += 1
        nframes, cmds, err = try_parse_stream(stream)
        known_ratio = (sum(1 for c in cmds if c in known) / len(cmds)) if cmds else 0.0
        if nframes >= args.min_frames and known_ratio >= 0.8:
            strong.append((len(stream), direction, nframes, known_ratio, cmds[:12]))
            continue
        hits, hcmds = scan_anywhere(stream)
        if hits:
            kr = sum(1 for c in hcmds if c in known) / len(hcmds)
            if hits >= args.min_frames and kr >= 0.5:
                weak.append((len(stream), direction, hits, kr, hcmds[:12]))

    print("流记录总数: %d" % total_chunks)
    print("\n=== 强命中（从流起点可连续切帧且命令号大多已知）: %d 条" % len(strong))
    for vol, d, nf, kr, cmds in sorted(strong, reverse=True)[: args.top]:
        names = [commands.name_of(c) or str(c) for c in cmds[:6]]
        print("  %s dir=%s 流=%dB 帧=%d 已知率=%.0f%%  前几帧: %s"
              % ("", d, vol, nf, kr * 100, ", ".join(names)))

    print("\n=== 弱命中（滑动搜到特征，但流起点不是帧边界）: %d 条" % len(weak))
    for vol, d, hits, kr, cmds in sorted(weak, reverse=True)[: args.top]:
        names = [commands.name_of(c) or str(c) for c in cmds[:6]]
        print("  dir=%s 流=%dB 命中=%d 已知率=%.0f%%  前几个命令: %s"
              % (d, vol, hits, kr * 100, ", ".join(names)))

    if not strong and not weak:
        print("\n❌ 没有找到任何赛尔号 17 字节头特征。")
        print("   可能原因：")
        print("   1) 游戏协议走 wss/TLS（抓到的 443 流都是密文）")
        print("   2) 抓包期间客户端没有连到游戏服（只连了启动器/CDN）")
        print("   3) 协议不是 17 字节头（与静态分析不符，需要重新核对）")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
