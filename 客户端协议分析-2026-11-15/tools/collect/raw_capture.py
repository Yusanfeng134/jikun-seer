# -*- coding: utf-8 -*-
"""用 raw socket 抓包（需要管理员）。

不依赖 pktmon，直接绑定网卡抓 IPv4/TCP。
用法（管理员 PowerShell）：
    python raw_capture.py --seconds 300 --out C:\pktcap\flash_raw
"""
import argparse
import os
import socket
import struct
import sys
import threading
import time


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=300)
    ap.add_argument("--out", default=r"C:\pktcap\flash_raw")
    a = ap.parse_args()

    if not is_admin():
        print("需要管理员权限")
        return 1

    local_ip = get_local_ip()
    print("本机 IP:", local_ip)
    print("注意：需要 SIO_RCVALL，仅 Windows 支持")

    os.makedirs(a.out, exist_ok=True)
    outfile = os.path.join(a.out, "capture_%s.bin"
                           % time.strftime("%H%M%S"))
    logfile = os.path.join(a.out, "capture.log")

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
        s.bind((local_ip, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
        # 打开混杂模式接收全部
        s.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
    except Exception as e:  # noqa: BLE001
        print("创建 raw socket 失败:", e)
        return 1

    print("开始抓包 ->", outfile)
    print(">>> 现在去雷小伊点 3V3 打一局 <<<")
    print("")

    f = open(outfile, "wb")
    lg = open(logfile, "w", encoding="utf-8")
    lg.write("start %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    lg.flush()

    count = 0
    want_ports = {1212, 1249, 1273, 1274, 1863, 1864}
    want_ips = {"101.35.207.167", "101.43.19.60", "111.229.85.11",
                "124.220.171.66"}
    t0 = time.time()
    s.settimeout(1.0)

    while time.time() - t0 < a.seconds:
        try:
            pkt, _addr = s.recvfrom(65535)
        except socket.timeout:
            continue
        except Exception as e:  # noqa: BLE001
            print("recv 异常:", e)
            break
        if len(pkt) < 20:
            continue
        ihl = (pkt[0] & 0x0F) * 4
        if pkt[9] != 6:            # 只留 TCP
            continue
        src = ".".join(str(b) for b in pkt[12:16])
        dst = ".".join(str(b) for b in pkt[16:20])
        tcp = pkt[ihl:]
        if len(tcp) < 20:
            continue
        sp, dp = struct.unpack(">HH", tcp[0:4])
        if not (dp in want_ports or sp in want_ports
                or dst in want_ips or src in want_ips):
            continue
        # 写：[2字节长度][原始包]
        f.write(struct.pack(">H", len(pkt)))
        f.write(pkt)
        count += 1
        doff = ((tcp[12] >> 4) * 4) if len(tcp) > 12 else 20
        payload = tcp[doff:]
        lg.write("%s %s:%d -> %s:%d len=%d payload=%d\n"
                 % (time.strftime("%H:%M:%S.%f")[:-3], src, sp, dst, dp,
                    len(pkt), len(payload)))
        lg.flush()
        if count % 50 == 0:
            print("\r  已抓 %d 个包" % count, end="", flush=True)

    s.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
    f.close()
    lg.write("end %s total=%d\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), count))
    lg.close()
    print("")
    print("完成: %d 个包 -> %s (%.1f KB)"
          % (count, outfile, os.path.getsize(outfile) / 1024))
    print("日志:", logfile)
    return 0


if __name__ == "__main__":
    sys.exit(main())
