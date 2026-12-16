# -*- coding: utf-8 -*-
"""统计 pcapng 里的所有连接与 payload，找出游戏流量。"""
import struct
import sys
from collections import Counter, defaultdict

PCAP = r"C:\pktcap\flash_cap\flash.pcapng"
FLASH_IPS = {"101.43.19.60", "111.229.85.11", "124.220.171.66"}


def parse(path):
    d = open(path, "rb").read()
    pos = 0
    pkts = []
    while pos + 8 <= len(d):
        bt = struct.unpack("<I", d[pos:pos + 4])[0]
        bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
        if bl < 12 or pos + bl > len(d):
            break
        if bt == 0x00000006:
            iface, _t1, _t2, cap, orig = struct.unpack(
                "<IIIII", d[pos + 8:pos + 28])
            pkts.append(d[pos + 28:pos + 28 + cap])
        pos += bl
    return pkts


def decode(pkt):
    if len(pkt) < 14:
        return None
    eth = struct.unpack(">H", pkt[12:14])[0]
    if eth == 0x0800 and len(pkt) >= 34:
        ip = pkt[14:]
        ihl = (ip[0] & 0x0F) * 4
        proto = ip[9]
        src = ".".join(str(b) for b in ip[12:16])
        dst = ".".join(str(b) for b in ip[16:20])
        if proto == 6 and len(ip) >= ihl + 20:
            tcp = ip[ihl:]
            sp, dp = struct.unpack(">HH", tcp[0:4])
            doff = (tcp[12] >> 4) * 4
            flags = tcp[13]
            payload = tcp[doff:]
            return ("ipv4", src, dst, sp, dp, flags, payload)
        return ("ipv4", src, dst, None, None, proto, b"")
    if eth == 0x86DD:
        return ("ipv6", None, None, None, None, 0, b"")
    return None


def main():
    pkts = parse(PCAP)
    print("数据包总数:", len(pkts))

    conns = Counter()
    payload_by_conn = defaultdict(list)
    for p in pkts:
        r = decode(p)
        if not r:
            continue
        kind, src, dst, sp, dp, flags, payload = r
        if kind == "ipv6":
            conns[("IPv6",)] += 1
            continue
        key = (src, sp, dst, dp)
        conns[key] += 1
        if payload:
            payload_by_conn[key].append((flags, payload))

    print("\n=== 所有 IPv4 连接 ===")
    for k, n in conns.most_common(30):
        if len(k) == 4:
            src, sp, dst, dp = k
            pls = payload_by_conn.get(k, [])
            total = sum(len(x[1]) for x in pls)
            mark = " *** FLASH ***" if (dst in FLASH_IPS or sp in (1249, 1863, 1864)
                                        or dp in (1249, 1863, 1864)) else ""
            print("  %-16s:%-6d -> %-16s:%-6d  包=%-4d 有负载包=%-3d 总负载=%d%s"
                  % (src, sp, dst, dp, n, len(pls), total, mark))

    print("\n=== 有负载的连接明细 ===")
    for k, pls in payload_by_conn.items():
        src, sp, dst, dp = k
        total = sum(len(x[1]) for x in pls)
        if total == 0:
            continue
        print("\n  %s:%d -> %s:%d  (%d 个有负载包, 共 %d 字节)"
              % (src, sp, dst, dp, len(pls), total))
        for i, (flags, pl) in enumerate(pls[:8], 1):
            print("    [%d] flags=0x%02x len=%d" % (i, flags, len(pl)))
            print("        hex:", pl[:100].hex())
            try:
                t = pl[:100].decode("utf-8")
                if t.isprintable():
                    print("        txt:", t[:90])
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    main()
