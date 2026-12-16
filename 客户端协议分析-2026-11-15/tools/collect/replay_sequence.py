"""按顺序重放官方客户端的一组 C2S 帧（用于验证会话能否在我们自己的连接上走完登录）。

做法：从抓包中取出某条连接的 C 方向帧（按 TCP 序号排序），保存；再新建连接按序发送，
     并持续读取服务端响应。

用法：
    python replay_sequence.py --extract        # 从抓包提取 1222 连接的 C 帧到 login_seq.json
    python replay_sequence.py --host H --port P --send 12
"""

from __future__ import annotations

import argparse
import binascii
import glob
import json
import os
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames                             # noqa: E402
from seerproto import commands                                     # noqa: E402

SEQ_PATH = r"C:\pktcap\login_seq.json"


def extract(cap_dir, port_lo=1200, port_hi=1300):
    myips = set(local_ips())
    seen = set()
    flows = {}
    order = []
    for f in sorted(glob.glob(os.path.join(cap_dir, "seg_*.pcapng"))):
        data = open(f, "rb").read()
        ifaces = parse_interfaces(data)
        for _ts, iface, pkt in parse_epb(data, ifaces):
            got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
            if not got:
                continue
            src, sport, dst, dport, seq, payload = got
            if not payload:
                continue
            if src not in myips:
                continue
            if not (port_lo <= dport <= port_hi):
                continue
            key = (str(dst), int(dport))
            mark = (key, seq, len(payload))
            if mark in seen:
                continue
            seen.add(mark)
            if key not in flows:
                flows[key] = []
                order.append(key)
            flows[key].append((seq, payload))

    # 选出含 1001 的那条
    best = None
    for key in order:
        buf = b"".join(p for _s, p in sorted(flows[key]))
        frames, _t = split_frames(buf)
        if any(c == 1001 for (_o, _t2, _v, c, _k) in frames):
            best = key
            break
    if not best:
        print("没找到含 1001 的连接")
        return None

    buf = b"".join(p for _s, p in sorted(flows[best]))
    frames, _t = split_frames(buf)
    seqs = []
    for (off, total, _ver, cmd, _chk) in frames:
        seqs.append({"cmd": cmd, "frame": binascii.hexlify(bytes(buf[off:off + total])).decode()})
    out = {"host": best[0], "port": best[1], "frames": seqs}
    json.dump(out, open(SEQ_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("已提取连接 %s:%d 的 C2S 帧 %d 个 -> %s" % (best[0], best[1], len(seqs), SEQ_PATH))
    for s in seqs[:10]:
        print("   cmd=%-6d len=%d" % (s["cmd"], len(s["frame"]) // 2))
    return out


def replay(host, port, count, seconds):
    data = json.load(open(SEQ_PATH, encoding="utf-8"))
    frames = data["frames"][:count]
    print("重放 %d 帧到 %s:%d" % (len(frames), host, port))
    s = socket.create_connection((host, port), timeout=6)
    s.settimeout(0.8)

    def drain(tag):
        buf = b""
        try:
            while True:
                c = s.recv(65536)
                if not c:
                    print("   [%s] 服务端关闭" % tag)
                    return False
                buf += c
        except socket.timeout:
            pass
        except Exception:                                # noqa: BLE001
            return False
        fr, _t = split_frames(buf)
        for (off, total, _v, cmd, _c) in fr[:8]:
            print("   [%s] S2C cmd=%-6d %-20s len=%d"
                  % (tag, cmd, commands.name_of(cmd) or "?", total))
        return True

    # 连发模式：服务端回 LOGIN_IN 后要求马上有后续帧，分开发会被关连接
    for i, fr in enumerate(frames):
        frame = bytes.fromhex(fr["frame"])
        try:
            s.sendall(frame)
        except Exception as e:                           # noqa: BLE001
            print("  发送第 %d 帧失败: %s" % (i, e))
            return 2
        print(" send #%d cmd=%d len=%d" % (i, fr["cmd"], len(frame)))
        time.sleep(0.03)
    print("全部发送完毕，继续读取 %.0fs…" % seconds)
    drain("burst")
    end = time.time() + seconds
    while time.time() < end:
        try:
            c = s.recv(65536)
        except socket.timeout:
            continue
        except Exception:                                # noqa: BLE001
            break
        if not c:
            print("服务端关闭")
            break
    s.close()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--extract", action="store_true")
    ap.add_argument("--cap", default=r"C:\pkttail\out")
    ap.add_argument("--host", default="")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--send", type=int, default=12)
    ap.add_argument("--seconds", type=float, default=6.0)
    args = ap.parse_args(argv)

    if args.extract:
        info = extract(args.cap)
        if not info:
            return 1
        host, port = info["host"], info["port"]
    else:
        host, port = args.host, args.port
        if not host:
            data = json.load(open(SEQ_PATH, encoding="utf-8"))
            host, port = data["host"], data["port"]
    return replay(host, port, args.send, args.seconds)


if __name__ == "__main__":
    sys.exit(main())
