"""完整匹配测试：登录 → 官方前置帧 → 45137 → 45139 → 等待 BP 请求。"""

from __future__ import annotations

import binascii
import glob
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames                             # noqa: E402
from seer_client import SeerClient, load_cfg

CAP = r"C:\pkttail\out"
OUT = r"C:\pktcap\prejoin_seq.json"


def extract_prejoin():
    """提取官方客户端从登录后到 45139（含）的 C2S 帧。"""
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
    key = max(flows, key=lambda k: len(flows[k]))
    buf = b"".join(p for _s, p in sorted(flows[key]))
    frames, _t = split_frames(buf)
    seq = []
    for (off, total, _v, cmd, _chk) in frames:
        body = buf[off + 17:off + total]
        if cmd == 1001:
            continue                      # 我们用自己的登录帧
        seq.append({"cmd": cmd, "body": binascii.hexlify(body).decode()})
        if cmd == 45139:
            break
    json.dump(seq, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("提取前置帧 %d 个 -> %s" % (len(seq), OUT))
    print("命令:", [x["cmd"] for x in seq])
    return seq


def main():
    seq = extract_prejoin()
    c = SeerClient(load_cfg(), log=lambda m: print(m, flush=True))
    ok, err = c.login()
    print("login:", ok, err)
    if not ok:
        return
    # 等登录数据推完
    last = time.time()
    t0 = time.time()
    while time.time() - t0 < 15:
        try:
            items = c.poll(0.2)
        except Exception:                                # noqa: BLE001
            break
        if items:
            last = time.time()
        if time.time() - last > 1.2:
            break
    print("开始补发前置帧…")
    for item in seq:
        cmd = int(item["cmd"])
        body = bytes.fromhex(item["body"])
        if cmd == 41228:                # 时间戳用当前时间
            body = int(time.time()).to_bytes(4, "big")
        try:
            c.send(cmd, body)
        except Exception as e:                           # noqa: BLE001
            print("发送 %d 失败: %s" % (cmd, e))
            return
        time.sleep(0.05)
        if cmd in (45137, 45139):
            print("  已发 %d" % cmd)
    print("等待匹配（最多 120 秒）…")
    t1 = time.time()
    got_bp = False
    while time.time() - t1 < 120:
        try:
            items = c.poll(0.25)
        except Exception as e:                           # noqa: BLE001
            print("断开:", e)
            break
        for cmd, body, chk in items:
            if cmd in (45137, 45139, 45141, 45144, 2404, 47341, 2504, 2506):
                print("  S2C cmd=%-6d len=%-5d %s" % (cmd, len(body) + 17,
                                                      binascii.hexlify(body[:24]).decode()))
            if cmd == 45144:
                got_bp = True
        if got_bp:
            print("!! 匹配成功，收到 BP 请求")
            break
    print("结果:", "匹配成功" if got_bp else "未匹配")
    c.close()


if __name__ == "__main__":
    main()
