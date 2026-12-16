# -*- coding: utf-8 -*-
"""探测 00 00 [type] [body] 格式。

发现：
  0000 01 0801 -> SILENT
  0000 02 0801 -> SILENT
  0000 10 0801 -> SILENT
  0000 00 0801 -> CLOSED
  0000 ff 0801 -> CLOSED

探测：
  1. type 的有效范围
  2. body 的长度限制
  3. 004字节后是否还能发
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863


def probe(data, wait=1.2):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
        s.sendall(data)
    except Exception as e:  # noqa: BLE001
        s.close()
        return "FAIL"
    s.settimeout(wait)
    try:
        d = s.recv(4096)
        s.close()
        return ("RESP:" + d.hex()) if d else "CLOSED"
    except socket.timeout:
        s.close()
        return "SILENT"
    except Exception:  # noqa: BLE001
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
        return "ERR"


def main():
    print("=" * 76)
    print("类型字节有效范围探测")
    print("=" * 76)

    print("\n【1】type 0x00 - 0x20（body = 08 01）")
    ok_types = []
    for t in range(0x00, 0x21):
        data = b"\x00\x00" + bytes([t]) + b"\x08\x01"
        r = probe(data, wait=0.8)
        if r == "SILENT":
            ok_types.append(t)
        print("  type=0x%02x -> %s" % (t, r))
        time.sleep(0.12)

    print("\n  ✅ 有效 type: %s"
          % " ".join("%02x" % t for t in ok_types))

    print("\n【2】body 长度限制（type=0x01）")
    for blen in (0, 1, 2, 3, 4, 5, 8, 12, 16, 20):
        body = bytes([0x08] * blen)
        data = b"\x00\x00\x01" + body
        r = probe(data, wait=0.8)
        print("  body=%2d 字节 (总%2d) -> %s" % (blen, len(data), r))
        time.sleep(0.12)

    print("\n【3】连续发送两个包（同一连接）")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
        pkt1 = b"\x00\x00\x01\x08\x01"
        s.sendall(pkt1)
        print("  包1 (%d字节) 已发" % len(pkt1))
        s.settimeout(0.8)
        try:
            d = s.recv(1024)
            print("    响应: %s" % (d.hex() if d else "关闭"))
            s.close()
            return
        except socket.timeout:
            print("    静默")
        pkt2 = b"\x00\x00\x02\x08\x02"
        s.sendall(pkt2)
        print("  包2 (%d字节) 已发" % len(pkt2))
        s.settimeout(1.2)
        try:
            d = s.recv(1024)
            print("    响应: %s" % (d.hex() if d else "关闭"))
        except socket.timeout:
            print("    静默（连接保持）")
    except Exception as e:  # noqa: BLE001
        print("  异常: %s" % e)
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())
