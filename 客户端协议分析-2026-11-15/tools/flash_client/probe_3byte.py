# -*- coding: utf-8 -*-
"""验证 3 字节头假设。

发现：<=3 字节接受，>=4 字节断开。
→ 服务器读 3 字节头，然后按头部给出的长度读 body。

测试：
  1. 3字节头 + 正确长度的 body
  2. 各种头格式
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863


def probe(data, wait=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
        s.sendall(data)
    except Exception as e:  # noqa: BLE001
        s.close()
        return "FAIL:" + str(e)[:25]
    s.settimeout(wait)
    try:
        d = s.recv(4096)
        s.close()
        return ("RESP:" + d.hex()) if d else "CLOSED"
    except socket.timeout:
        s.close()
        return "SILENT"
    except Exception as e:  # noqa: BLE001
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
        return "ERR:" + str(e)[:25]


def main():
    print("=" * 76)
    print("3 字节头假设验证 %s:%d" % (HOST, PORT))
    print("=" * 76)

    # 格式假设： [类型1][长度2大端] 或 [长度2大端][类型1] 或 [len1][type1][len1]
    tests = []

    # A. [2字节长度][1字节类型]，body 为空
    tests.append(("A: 0000 00 (len=0,type=0)", b"\x00\x00\x00"))
    tests.append(("A: 0000 01 (len=0,type=1)", b"\x00\x00\x01"))
    tests.append(("A: 0001 00 + 1字节body", b"\x00\x01\x00\x08"))

    # B. [1字节类型][2字节长度]
    tests.append(("B: 00 0000 (type=0,len=0)", b"\x00\x00\x00"))
    tests.append(("B: 01 0000 (type=1,len=0)", b"\x01\x00\x00"))
    tests.append(("B: 01 0001 + 08", b"\x01\x00\x01\x08"))

    # C. [1字节len][1字节type][1字节保留]
    tests.append(("C: 00 00 00", b"\x00\x00\x00"))
    tests.append(("C: 01 00 00 + 08", b"\x01\x00\x00\x08"))

    # D. 3字节头 + 递增 body 长度
    for bodylen in (0, 1, 2, 3, 4, 6):
        hdr = struct.pack(">H", bodylen) + b"\x00"
        body = bytes([0x08] * bodylen)
        tests.append(("D: len=%d type=0" % bodylen, hdr + body))

    # E. 尝试 [0x00 0x00][单字节类型][protobuf]
    for t in (0x00, 0x01, 0x02, 0x10, 0xff):
        tests.append(("E: 0000 %02x 0801" % t,
                      b"\x00\x00" + bytes([t]) + b"\x08\x01"))

    seen = set()
    for label, data in tests:
        key = data.hex()
        if key in seen:
            continue
        seen.add(key)
        r = probe(data)
        icon = "★" if r.startswith("RESP") else (
            "○" if r == "SILENT" else "✗")
        print("  %s %-28s %-24s %s"
              % (icon, label, data.hex()[:24], r[:36]))
        time.sleep(0.22)


if __name__ == "__main__":
    sys.exit(main())
