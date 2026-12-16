# -*- coding: utf-8 -*-
"""分析 raw socket 抓到的 Flash 版真实游戏帧。"""
import os
import struct
import sys

CAP = r"C:\pktcap\flash_raw2\cap_090758.bin"


def parse(path):
    d = open(path, "rb").read()
    pos = 0
    pkts = []
    while pos + 2 <= len(d):
        ln = struct.unpack(">H", d[pos:pos + 2])[0]
        pos += 2
        if ln <= 0 or pos + ln > len(d):
            break
        pkts.append(d[pos:pos + ln])
        pos += ln
    return pkts


def decode(pkt):
    if len(pkt) < 20:
        return None
    ihl = (pkt[0] & 0x0F) * 4
    if pkt[9] != 6:
        return None
    src = ".".join(str(b) for b in pkt[12:16])
    dst = ".".join(str(b) for b in pkt[16:20])
    tcp = pkt[ihl:]
    if len(tcp) < 20:
        return None
    sp, dp = struct.unpack(">HH", tcp[0:4])
    seq = struct.unpack(">I", tcp[4:8])[0]
    flags = tcp[13]
    doff = (tcp[12] >> 4) * 4
    payload = tcp[doff:]
    return src, sp, dst, dp, seq, flags, payload


def main():
    if not os.path.exists(CAP):
        print("找不到", CAP)
        return 1
    pkts = parse(CAP)
    print("总包数:", len(pkts))

    up = []
    down = []
    for p in pkts:
        r = decode(p)
        if not r:
            continue
        src, sp, dst, dp, seq, flags, pl = r
        if dst == "101.35.207.167":
            up.append((seq, flags, pl))
        elif src == "101.35.207.167":
            down.append((seq, flags, pl))

    print("上行(客户端->服务器): %d 个" % len(up))
    print("下行(服务器->客户端): %d 个" % len(down))

    print("\n" + "=" * 74)
    print("=== 上行帧（我们发出去的）===")
    print("=" * 74)
    up.sort()
    for i, (seq, flags, pl) in enumerate(up[:40], 1):
        if not pl:
            continue
        print("\n[%d] seq=%d flags=0x%02x len=%d" % (i, seq, flags, len(pl)))
        print("    hex: %s" % pl[:64].hex())
        # 显示 ASCII
        a = "".join(chr(c) if 32 <= c < 127 else "." for c in pl[:64])
        print("    asc: %s" % a)

    print("\n" + "=" * 74)
    print("=== 下行帧（服务器返回的）===")
    print("=" * 74)
    down.sort()
    for i, (seq, flags, pl) in enumerate(down[:40], 1):
        if not pl:
            continue
        print("\n[%d] seq=%d flags=0x%02x len=%d" % (i, seq, flags, len(pl)))
        print("    hex: %s" % pl[:64].hex())
        a = "".join(chr(c) if 32 <= c < 127 else "." for c in pl[:64])
        print("    asc: %s" % a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
