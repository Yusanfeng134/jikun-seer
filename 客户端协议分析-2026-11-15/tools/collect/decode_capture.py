"""把抓到的游戏服流对齐到帧边界、解码成帧表，并做"校验字递推"验证。

用法：
    python decode_capture.py game1201.bin
    python decode_capture.py game1201.bin --save frames.jsonl --show 40
    python decode_capture.py game1201.bin --peek

为什么需要"对齐"：TCP 抓包通常从流的第一个**已捕获**载荷开始，那个位置不一定是帧边界
（抓包开始时可能已经有半帧在途）。所以先在流里找一个偏移，使从该处能连续切出最多帧。

校验字验证（这是 U2 的关键实验）：
    客户端 packHead 写完某包后 _result = 该包头 @13；
    下一包（cmdID>1000）的 @13 应等于 f(上一包@13, 本包cmd, 本包正文)。
    因此**不需要知道种子**，只要抓到的包是连续未丢的，相邻两包就能互相验证。
"""

from __future__ import annotations

import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))
from seerproto import battle, commands, framing, header as H, peak  # noqa: E402


def iter_chunks(path):
    data = open(path, "rb").read()
    pos, n = 0, len(data)
    while pos + 13 <= n:
        ts = int.from_bytes(data[pos:pos + 8], "little")
        direction = chr(data[pos + 8])
        length = int.from_bytes(data[pos + 9:pos + 13], "big")
        pos += 13
        if length > 64 * 1024 * 1024 or pos + length > n:
            raise ValueError("记录损坏 pos=%d len=%d" % (pos, length))
        yield ts, direction, data[pos:pos + length]
        pos += length


def parse_from(stream: bytes, offset: int):
    """从 offset 起按帧解析，返回 (frames, consumed, error)"""
    dec = framing.FrameDecoder()
    dec.feed(stream[offset:])
    frames = []
    while True:
        try:
            f = dec.next_frame()
        except framing.FrameError as e:
            return frames, offset + (len(stream) - offset - dec.buffered()), str(e)
        if f is None:
            break
        frames.append(f)
    return frames, len(stream), None


def resync(stream: bytes, expect_versions=None, max_scan: int = 65536):
    """找最佳起始偏移。

    实测版本字节（第 5 字节）不是固定值，它是**每包标志位**：
      C2S: 0x31
      S2C: 0x3e（普通）、0x01（技能结算/回合 buff 这一族）
    所以默认接受这三个值，再由"连续可解析 + 命令号已知"打分选边界。
    """
    known = set(commands.BY_VALUE)
    ok_versions = set(expect_versions) if expect_versions else {0x31, 0x3E, 0x01}
    best = (0, [], -1.0, None)
    candidates = {0}
    limit = min(len(stream) - H.HEAD_LEN, max_scan)
    for i in range(limit):
        total = int.from_bytes(stream[i:i + 4], "big")
        if H.HEAD_LEN <= total <= 8388608 and stream[i + 4] in ok_versions:
            candidates.add(i)
    for off in sorted(candidates):
        frames, consumed, err = parse_from(stream, off)
        frames = [f for f in frames if f.header.version in ok_versions]
        good = [f for f in frames if f.header.cmd in known]
        if len(frames) < 1:
            continue
        score = len(frames) + (len(good) / max(1, len(frames)))
        if score > best[2]:
            best = (off, frames, score, {"known_ratio": len(good) / len(frames),
                                         "consumed": consumed, "err": err,
                                         "total": len(stream)})
    return best


def checksum_stats(pairs):
    """pairs: [(前帧, 后帧)] —— 只统计**真正相邻**的 C2S 包对。"""
    ok = bad = 0
    first_bad = None
    for prev, cur in pairs:
        cmd, body, ck = cur.header.cmd, cur.body, cur.header.result
        if cmd <= 1000 or prev.header.cmd <= 1000:
            continue
        expect = H.ChecksumState(initial=prev.header.result).next(cmd, body)
        if expect == ck:
            ok += 1
        else:
            bad += 1
            if first_bad is None:
                first_bad = {"cmd": cmd, "name": commands.name_of(cmd),
                             "expect": expect, "actual": ck, "body_len": len(body),
                             "prev_cmd": prev.header.cmd}
    return {"ok": ok, "bad": bad, "first_bad": first_bad}


def pick_decoder(cmd, body):
    try:
        d = peak.decode(cmd, body)
        if d:
            return d
        return battle.decode(cmd, body)
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--show", type=int, default=30, help="打印前多少帧")
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--save", help="把全部帧写成 JSONL")
    args = ap.parse_args(argv)

    streams = {"C": [], "S": []}
    for ts, direction, chunk in iter_chunks(args.path):
        if direction in streams:
            streams[direction].append(chunk)

    all_rows = []
    for direction in ("C", "S"):
        pieces = streams.get(direction) or []
        if not pieces:
            continue
        total_bytes = sum(len(p) for p in pieces)
        frames_all = []
        adjacent = []          # 同一段内真正相邻的帧对
        resync_offsets = 0
        unparsed = 0
        for piece in pieces:
            vers = (0x31,) if direction == "C" else (0x3E, 0x01)
            off, frames, score, meta = resync(piece, vers)
            if off:
                resync_offsets += 1
            if frames:
                frames_all.extend(frames)
                adjacent.extend(zip(frames, frames[1:]))
            unparsed += len(piece) - (meta["consumed"] if meta else 0)
        known = sum(1 for f in frames_all if f.header.cmd in commands.BY_VALUE)
        print("=" * 100)
        print("方向 %s: %d 段 / %d 字节 -> 切出 %d 帧（%d 段需跳过前缀），"
              "已知命令率 %.0f%%，未消费 %d 字节"
              % (direction, len(pieces), total_bytes, len(frames_all),
                 resync_offsets, (known / len(frames_all) * 100) if frames_all else 0,
                 unparsed))
        vers = {}
        for f in frames_all:
            vers[f.header.version] = vers.get(f.header.version, 0) + 1
        print("  版本字节分布: %s" % {hex(k): v for k, v in sorted(vers.items())})
        for f in frames_all:
            all_rows.append((direction, f))
        if direction == "C":
            st = checksum_stats(adjacent)
            tot = st["ok"] + st["bad"]
            print("  校验字递推（仅同一段内相邻包）：命中 %d / 不匹配 %d  => 命中率 %s"
                  % (st["ok"], st["bad"],
                     ("%.1f%%" % (st["ok"] * 100.0 / tot)) if tot else "n/a"))
            if st["first_bad"]:
                b = st["first_bad"]
                print("  首个不匹配: 前帧 cmd=%d 本帧 cmd=%d(%s) 期望 %d 实际 %d 正文 %d 字节"
                      % (b["prev_cmd"], b["cmd"], b["name"], b["expect"], b["actual"],
                         b["body_len"]))

    # 命令统计
    from collections import Counter
    cnt = Counter()
    for direction, f in all_rows:
        cnt[(direction, f.header.cmd)] += 1
    print("=" * 100)
    print("命令统计（按次数）:")
    for (direction, cmd), n in cnt.most_common(25):
        print("  %s %-6d %-30s ×%d" % (direction, cmd, commands.name_of(cmd) or "?", n))

    # 帧表
    print("=" * 100)
    print("帧表（前 %d 帧）:" % args.show)
    print("  %-4s %-7s %-28s %-10s %s" % ("dir", "cmd", "name", "user/result", "body"))
    for i, (direction, f) in enumerate(all_rows[: args.show]):
        body = f.body[:40].hex()
        if len(f.body) > 40:
            body += "…(%d)" % len(f.body)
        print("  %-4s %-9d %-28s %s"
              % (direction, f.header.cmd, commands.name_of(f.header.cmd) or "?", body))
        if args.peek and f.body:
            d = pick_decoder(f.header.cmd, f.body)
            if d:
                print("        └─ %s" % d)

    if args.save:
        import json
        with open(args.save, "w", encoding="utf-8") as fh:
            for direction, f in all_rows:
                rec = {
                    "dir": direction, "len": f.header.length, "ver": f.header.version,
                    "cmd": f.header.cmd, "name": commands.name_of(f.header.cmd),
                    "userID": f.header.user_id, "fifth": f.header.result,
                    "body_hex": f.body.hex(),
                }
                if args.peek and f.body:
                    rec["decoded"] = pick_decoder(f.header.cmd, f.body)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print("已写出 %s（%d 帧）" % (args.save, len(all_rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
