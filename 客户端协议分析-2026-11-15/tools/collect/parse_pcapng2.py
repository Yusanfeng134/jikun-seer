# -*- coding: utf-8 -*-
"""正确解析 pcapng（pktmon 生成的格式）。"""
import struct
import sys

PCAP = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\flash_cap\flash.pcapng"


def main():
    d = open(PCAP, "rb").read()
    print("文件大小:", len(d))
    pos = 0
    n = 0
    iface_types = []
    while pos + 8 <= len(d):
        bt = struct.unpack("<I", d[pos:pos + 4])[0]
        bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
        if bl < 12 or pos + bl > len(d):
            print("[!] 块长度异常 @%d type=0x%08x len=%d" % (pos, bt, bl))
            break
        if bt == 0x0A0D0D0A:
            print("[SHB] @%d len=%d" % (pos, bl))
            pos += bl
            continue
        if bt == 0x00000001:
            lt = struct.unpack("<H", d[pos + 8:pos + 10])[0]
            iface_types.append(lt)
            print("[IDB] linktype=%d" % lt)
            pos += bl
            continue
        if bt == 0x00000006:
            iface, tsh, tsl, cap, orig = struct.unpack(
                "<IIIII", d[pos + 8:pos + 28])
            pkt = d[pos + 28:pos + 28 + cap]
            n += 1
            print("\n=== 包 %d === iface=%d cap=%d orig=%d" % (n, iface, cap, orig))
            print("  原始 hex:", pkt[:64].hex())
            decode(pkt, iface_types[iface] if iface < len(iface_types) else 1)
            pos += bl
            continue
        if bt == 0x00000003:
            pos += bl
            continue
        pos += bl
    print("\n数据包总数: %d" % n)


def decode(pkt, linktype):
    # linktype 1 = Ethernet
    if linktype == 1 and len(pkt) >= 14:
        eth = struct.unpack(">H", pkt[12:14])[0]
        if eth == 0x0800:
            ip = pkt[14:]
            ihl = (ip[0] & 0x0F) * 4
            proto = ip[9]
            src = ".".join(str(b) for b in ip[12:16])
            dst = ".".join(str(b) for b in ip[16:20])
            print("  IPv4 %s -> %s proto=%d" % (src, dst, proto))
            if proto == 6 and len(ip) > ihl + 20:
                tcp = ip[ihl:]
                sp, dp = struct.unpack(">HH", tcp[0:4])
                flags = tcp[13]
                doff = (tcp[12] >> 4) * 4
                payload = tcp[doff:]
                print("  TCP %d->%d flags=0x%02x payload=%d" % (sp, dp, flags, len(payload)))
                if payload:
                    print("   payload:", payload[:80].hex())
        else:
            print("  EtherType 0x%04x" % eth)
    else:
        # pktmon 有时用 linktype 0 (NULL) 或原始 IP
        if len(pkt) > 20 and (pkt[0] >> 4) == 4:
            ihl = (pkt[0] & 0x0F) * 4
            src = ".".join(str(b) for b in pkt[12:16])
            dst = ".".join(str(b) for b in pkt[16:20])
            print("  RawIPv4 %s -> %s proto=%d" % (src, dst, pkt[9]))


if __name__ == "__main__":
    main()
