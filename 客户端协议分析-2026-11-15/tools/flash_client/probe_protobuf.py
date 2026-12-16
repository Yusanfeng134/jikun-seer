# -*- coding: utf-8 -*-
"""探测服务器期望的 protobuf 握手格式。

发现：发送 b'\\x08\\x01' 后连接保持（不像其他格式会被断开）。
→ 服务器在解析 protobuf 字段

尝试：
  1. 完整的 protobuf 消息
  2. 看服务器对每种格式的反应（断开/静默/响应）
"""
import socket
import struct
import sys
import time

HOSTS = [
    ("101.43.19.60", 1863),
    ("111.229.85.11", 1863),
    ("101.35.207.167", 1273),
]


def probe(host, port, data, wait=2.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((host, port))
    except Exception as e:  # noqa: BLE001
        s.close()
        return "CONN_FAIL", str(e)[:40]
    try:
        s.sendall(data)
    except Exception as e:  # noqa: BLE001
        s.close()
        return "SEND_FAIL", str(e)[:40]

    s.settimeout(wait)
    try:
        d = s.recv(4096)
        s.close()
        if d:
            return "RESPONSE", d.hex()
        return "CLOSED", ""
    except socket.timeout:
        s.close()
        return "SILENT", ""
    except Exception as e:  # noqa: BLE001
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
        return "ERROR", str(e)[:40]


def main():
    print("=" * 76)
    print("Protobuf 握手格式探测")
    print("=" * 76)

    # 各种 protobuf 消息
    tests = {
        "08 01": b"\x08\x01",
        "08 00": b"\x08\x00",
        "08 01 10 01": b"\x08\x01\x10\x01",
        "12 02 0100": b"\x12\x02\x01\x00",
        "0a 01 00": b"\x0a\x01\x00",
        "08 01 12 00": b"\x08\x01\x12\x00",
        "纯4字节 00000000": b"\x00\x00\x00\x00",
        "纯4字节 01000000": b"\x01\x00\x00\x00",
        "长度头+08 01": struct.pack(">I", 6) + b"\x08\x01",
        "长度头+空": struct.pack(">I", 4),
        "08 01 后关闭": b"\x08\x01",
    }

    for host, port in HOSTS:
        print("\n" + "━" * 76)
        print("%s:%d" % (host, port))
        print("━" * 76)
        for label, data in tests.items():
            status, detail = probe(host, port, data, wait=1.2)
            icon = {"SILENT": "○", "CLOSED": "✗", "RESPONSE": "★",
                    "ERROR": "!", "CONN_FAIL": "×", "SEND_FAIL": "×"}.get(
                        status, "?")
            print("  %s %-22s %-10s %s"
                  % (icon, label, status, detail[:40]))
            time.sleep(0.25)


if __name__ == "__main__":
    sys.exit(main())
