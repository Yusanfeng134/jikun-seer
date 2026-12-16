# -*- coding: utf-8 -*-
"""解析 pcapng：打印所有包的 IP/端口/长度/前若干字节。"""
import struct
import sys

PCAP = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\flash_cap\flash.pcapng"


def main():
    d = open(PCAP, "rb").read()
    print("文件大小:", len(d))
    pos = 0
    n = 0
    link_types = {}
    while pos + 12 <= len(d):
        btype = struct.unpack("<I", d[pos:pos + 4])[0]
        if btype == 0x0A0D0D0A:      # SHB
            pos += 12
            while pos + 12 <= len(d):
                bt, bl = struct.unpack("<II", d[pos:pos + 8])
                if bt == 0:
                    pos += bl
                    break
                pos += bl
            continue
        if btype == 0x00000001:      # IDB
            bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
            lt = struct.unpack("<H", d[pos + 8:pos + 10])[0]
            link_types[lt] = link_types.get(lt, 0) + 1
            pos += bl
            continue
        if btype == 0x00000006:      # EPB
            bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
            iface, tsh, tsl, cap, orig = struct.unpack(
                "<IIIII", d[pos + 8:pos + 28])
            pkt = d[pos + 28:pos + 28 + cap]
            n += 1
            print("\n=== 包 %d ===  iface=%d 捕获=%d 原始=%d"
                  % (n, iface, cap, orig))
            parse_frame(pkt)
            pos += bl
            continue
        if btype == 0x00000003:      # SPB
            bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
            pos += bl
            continue
        # 未知块
        if pos + 8 > len(d):
            break
        bl = struct.unpack("<I", d[pos + 4:pos + 8])[0]
        if bl < 12 or bl > len(d):
            break
        pos += bl
    print("\n共解析 %d 个数据包" % n)
    print("链路类型:", link_types)


def parse_frame(pkt):
    if len(pkt) < 34:
        print("  过短:", pkt[:16].hex())
        return
    # 假设 Ethernet
    eth_type = struct.unpack(">H", pkt[12:14])[0]
    print("  EtherType: 0x%04x" % eth_type)
    if eth_type != 0x0800:
        print("  非 IPv4，前 32 字节:", pkt[:32].hex())
        return
    ip = pkt[14:]
    ihl = (ip[0] & 0x0F) * 4
    proto = ip[9]
    src = ".".join(str(b) for b in ip[12:16])
    dst = ".".join(str(b) for b in ip[16:20])
    total = struct.unpack(">H", ip[2:4])[0]
    print("  IP %s -> %s  proto=%d  len=%d" % (src, dst, proto, total))
    if proto != 6:
        return
    tcp = ip[ihl:]
    sport, dport = struct.unpack(">HH", tcp[0:4])
    seq = struct.unpack(">I", tcp[4:8])[0]
    doff = (tcp[12] >> 4) * 4
    flags = tcp[13]
    payload = tcp[doff:]
    print("  TCP %d -> %d  seq=%d flags=0x%02x payload=%d 字节"
          % (sport, dport, seq, flags, len(payload)))
    if payload:
        print("  payload hex:", payload[:120].hex())
        try:
            print("  payload ascii:", payload[:120].decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
