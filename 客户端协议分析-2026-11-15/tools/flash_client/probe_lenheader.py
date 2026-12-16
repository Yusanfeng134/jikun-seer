# -*- coding: utf-8 -*-
"""验证 2 字节长度头假设。

如果服务器是 [2字节长度][body]：
  发送 00 00 (长度0，空body) 应该被接受
  发送 00 02 08 01 (长度2) 应该被接受
"""
import socket
import struct
import sys
import time

TARGETS = [
    ("101.43.19.60", 1863),
    ("101.35.207.167", 1273),
]


def probe(host, port, data, wait=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((host, port))
        s.sendall(data)
    except Exception as e:  # noqa: BLE001
        s.close()
        return "FAIL:" + str(e)[:30]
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
        return "ERR:" + str(e)[:30]


def main():
    print("=" * 76)
    print("2字节长度头假设验证")
    print("=" * 76)

    tests = {
        "00 00 (len=0)": b"\x00\x00",
        "00 02 + 0801": b"\x00\x02\x08\x01",
        "00 02 + 0a00": b"\x00\x02\x0a\x00",
        "00 01 + 08": b"\x00\x01\x08",
        "00 04 + 08011001": b"\x00\x04\x08\x01\x10\x01",
        "小端 02 00 + 0801": b"\x02\x00\x08\x01",
        "00 06 + 长度4+0801": b"\x00\x06" + struct.pack(">I", 6) + b"\x08\x01",
        "4字节len=0": struct.pack(">I", 0),
        "4字节len=6+0801": struct.pack(">I", 6) + b"\x08\x01",
        "1字节len=2+0801": b"\x02\x08\x01",
    }

    for host, port in TARGETS:
        print("\n" + "━" * 76)
        print("%s:%d" % (host, port))
        print("━" * 76)
        for label, data in tests.items():
            r = probe(host, port, data)
            icon = "★" if r.startswith("RESP") else (
                "○" if r == "SILENT" else "✗")
            print("  %s %-26s %-14s %s"
                  % (icon, label, data.hex()[:20], r[:40]))
            time.sleep(0.25)


if __name__ == "__main__":
    sys.exit(main())
