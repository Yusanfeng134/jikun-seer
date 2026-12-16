"""命令行：把原始字节流切成帧并打印。

用法：
    python -m seerproto.cli capture.bin                 # 二进制抓包
    python -m seerproto.cli capture.hex --hex           # 十六进制文本（忽略空白/0x/逗号）
    python -m seerproto.cli capture.bin --body-limit 64
    python -m seerproto.cli capture.bin --peek          # 额外尝试解码巅峰/背包响应

方向标记约定（P1 中继落盘格式建议）：
    [8 字节时间戳 us][1 字节方向 'C'/'S'][帧字节...]   ← 用 --tagged 解析
"""

from __future__ import annotations

import argparse
import sys

from . import commands, framing, header as H, peak, battle


def load(path: str, is_hex: bool) -> bytes:
    raw = open(path, "rb").read()
    if not is_hex:
        return raw
    s = raw.decode("ascii", "ignore")
    for ch in " \t\r\n,;:-":
        s = s.replace(ch, "")
    s = s.replace("0x", "").replace("0X", "")
    if len(s) % 2:
        s = s[:-1]
    return bytes.fromhex(s)


def iter_tagged(data: bytes):
    """解析 [u64 时间戳][1B 方向][完整帧] 结构。"""
    pos = 0
    while pos + 9 <= len(data):
        ts = int.from_bytes(data[pos:pos + 8], "little")
        direction = chr(data[pos + 8])
        pos += 9
        if pos + 4 > len(data):
            return
        length = int.from_bytes(data[pos:pos + 4], "big")
        if length < H.HEAD_LEN or length > H.PACKAGE_MAX or pos + length > len(data):
            return
        raw = data[pos:pos + length]
        pos += length
        hdr = H.decode_header(raw)
        yield ts, direction, framing.Frame(header=hdr, body=raw[H.HEAD_LEN:], raw=raw)


def iter_chunks(data: bytes):
    """解析 run_capture.py 的落盘格式： [u64 ts LE][1B dir][u32 len BE][payload]"""
    pos = 0
    n = len(data)
    while pos + 13 <= n:
        ts = int.from_bytes(data[pos:pos + 8], "little")
        direction = chr(data[pos + 8])
        length = int.from_bytes(data[pos + 9:pos + 13], "big")
        pos += 13
        if length > 8 * 1024 * 1024 or pos + length > n:
            raise ValueError("记录损坏：pos=%d len=%d 剩余=%d" % (pos, length, n - pos))
        yield ts, direction, data[pos:pos + length]
        pos += length


def run_stream(data: bytes, args) -> int:
    """按方向分别重组 TCP 流，输出帧表 + 自检统计。"""
    decoders = {"C": framing.FrameDecoder(), "S": framing.FrameDecoder()}
    stats = {d: {"chunks": 0, "bytes": 0, "frames": 0, "bad": 0} for d in ("C", "S")}
    unknown = {}
    rows = []
    t0 = None
    for ts, direction, chunk in iter_chunks(data):
        if direction not in decoders:
            continue
        if t0 is None:
            t0 = ts
        st = stats[direction]
        st["chunks"] += 1
        st["bytes"] += len(chunk)
        dec = decoders[direction]
        dec.feed(chunk)
        while True:
            try:
                f = dec.next_frame()
            except framing.FrameError:
                st["bad"] += 1
                continue
            if f is None:
                break
            st["frames"] += 1
            rows.append(((ts - t0) / 1e6, direction, f))
            if f.header.cmd not in commands.BY_VALUE:
                unknown[f.header.cmd] = unknown.get(f.header.cmd, 0) + 1

    if not rows:
        print("没有从流里重组出任何帧。")
        print("检查：抓到的字节是不是从帧边界开始；方向是否混淆。")
        for d in ("C", "S"):
            print("  %s: %d 块 / %d 字节" % (d, stats[d]["chunks"], stats[d]["bytes"]))
        return 2

    print("%-9s %-3s %-5s %-11s %-26s %s"
          % ("t(s)", "dir", "ver", "cmd", "name", "body"))
    print("-" * 118)
    for t, direction, f in rows:
        name = commands.name_of(f.header.cmd) or ""
        body = f.body[: args.body_limit].hex()
        if len(f.body) > args.body_limit:
            body += "…(%d)" % len(f.body)
        print("%-9.3f %-3s 0x%02X  %-11d %-26s %s"
              % (t, direction, f.header.version, f.header.cmd, name, body))
        if args.peek and f.body:
            try:
                dec = peak.decode(f.header.cmd, f.body) or battle.decode(f.header.cmd, f.body)
            except Exception as e:  # noqa: BLE001
                dec = {"_error": str(e)}
            if dec:
                print("      └─ %s" % dec)

    print("-" * 118)
    for d in ("C", "S"):
        s = stats[d]
        print("方向 %s: %d 块 / %d 字节 -> %d 帧（坏长度 %d）"
              % (d, s["chunks"], s["bytes"], s["frames"], s["bad"]))
    if unknown:
        print("未知命令码（CommandID 里没有，需注意）：")
        for c, cnt in sorted(unknown.items()):
            print("   %d (0x%X) × %d" % (c, c, cnt))
    if args.save:
        import json
        with open(args.save, "w", encoding="utf-8") as fh:
            for t, direction, f in rows:
                fh.write(json.dumps({
                    "t": round(t, 6), "dir": direction, "ver": f.header.version,
                    "cmd": f.header.cmd, "name": commands.name_of(f.header.cmd),
                    "userID": f.header.user_id, "result_or_checksum": f.header.result,
                    "body_hex": f.body.hex(),
                }, ensure_ascii=False) + "\n")
        print("已写出帧表 %s（%d 行）" % (args.save, len(rows)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="赛尔号客户端封包切帧/解码")
    ap.add_argument("path")
    ap.add_argument("--hex", action="store_true", help="输入是十六进制文本")
    ap.add_argument("--tagged", action="store_true", help="输入带 [u64 ts][方向] 标签")
    ap.add_argument("--stream", action="store_true",
                    help="输入是 run_capture.py 的落盘格式，按方向重组 TCP 流")
    ap.add_argument("--body-limit", type=int, default=48, help="正文最多打印多少字节")
    ap.add_argument("--peek", action="store_true", help="尝试解码已知命令的正文")
    ap.add_argument("--save", help="把帧表写成 JSONL")
    args = ap.parse_args(argv)

    data = load(args.path, args.hex)

    if args.stream:
        return run_stream(data, args)

    rows = []
    if args.tagged:
        for ts, direction, f in iter_tagged(data):
            rows.append((ts, direction, f))
    else:
        for i, f in enumerate(framing.iter_frames(data)):
            rows.append((None, "?", f))

    if not rows:
        print("没有切出任何帧。可能原因：文件不是从帧边界开始 / 需要更多数据 / 长度字段非法。")
        return 2

    print("%-4s %-10s %-6s %-5s %-11s %-24s %s"
          % ("#", "ts(us)", "dir", "ver", "cmd", "name", "body"))
    print("-" * 110)
    for i, (ts, direction, f) in enumerate(rows):
        name = commands.name_of(f.header.cmd) or ""
        body = f.body[: args.body_limit].hex()
        if len(f.body) > args.body_limit:
            body += "…(%d)" % len(f.body)
        print("%-4d %-10s %-6s 0x%02X  %-11d %-24s %s"
              % (i, ts if ts is not None else "-", direction,
                 f.header.version, f.header.cmd, name, body))
        if args.peek and f.body:
            try:
                dec = peak.decode(f.header.cmd, f.body)
            except Exception as e:      # noqa: BLE001
                dec = {"_error": str(e)}
            if dec:
                print("      └─ %s" % dec)

    print("-" * 110)
    print("共 %d 帧" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
