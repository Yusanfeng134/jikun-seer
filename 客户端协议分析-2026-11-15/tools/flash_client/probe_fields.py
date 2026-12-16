# -*- coding: utf-8 -*-
"""系统性探测 protobuf 字段定义。

方法：发送 field N + 各种 wire type + 各种值，看哪个合法。

wire type:
  0 = varint
  1 = 64-bit
  2 = length-delimited
  3 = start group (废弃)
  4 = end group (废弃)
  5 = 32-bit
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863


def probe(data, wait=1.0):
    """返回 SILENT / CLOSED / RESPONSE"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
        s.sendall(data)
    except Exception:  # noqa: BLE001
        s.close()
        return "FAIL"
    s.settimeout(wait)
    try:
        d = s.recv(4096)
        s.close()
        if d:
            return "RESP:" + d.hex()
        return "CLOSED"
    except socket.timeout:
        s.close()
        return "SILENT"
    except Exception:  # noqa: BLE001
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
        return "ERROR"


def main():
    print("=" * 76)
    print("protobuf 字段探测 %s:%d" % (HOST, PORT))
    print("=" * 76)

    # ---- 1) 探测 field 1 的所有 wire type ----
    print("\n【1】field 1 的各 wire type")
    for wt in range(6):
        key = (1 << 3) | wt
        if wt == 0:
            data = bytes([key, 1])
        elif wt == 1:
            data = bytes([key]) + b"\x00" * 8
        elif wt == 2:
            data = bytes([key, 0])          # 空 bytes
        elif wt in (3, 4):
            data = bytes([key])
        elif wt == 5:
            data = bytes([key]) + b"\x00" * 4
        r = probe(data)
        print("  field1 wt=%d  0x%02x %-14s -> %s"
              % (wt, key, data.hex(), r))
        time.sleep(0.2)

    # ---- 2) 探测 field 2-6 的 wire type 0 ----
    print("\n【2】field 2-6, wire type 0 (varint)")
    for fld in range(2, 7):
        key = (fld << 3) | 0
        data = bytes([0x08, 1, key, 1])
        r = probe(data)
        print("  field1=1 + field%d=1      %-18s -> %s"
              % (fld, data.hex(), r))
        time.sleep(0.2)

    # ---- 3) 单字段各编号 ----
    print("\n【3】单字段 (wt=0, value=1) 编号 1-12")
    for fld in range(1, 13):
        key = (fld << 3) | 0
        data = bytes([key, 1])
        r = probe(data)
        mark = "★" if r == "SILENT" else " "
        print("  %s field%-2d  %-12s -> %s" % (mark, fld, data.hex(), r))
        time.sleep(0.2)

    # ---- 4) 单字段 wt=2 (length-delimited) ----
    print("\n【4】单字段 wt=2 (length-delimited, 空) 编号 1-12")
    for fld in range(1, 13):
        key = (fld << 3) | 2
        data = bytes([key, 0])
        r = probe(data)
        mark = "★" if r == "SILENT" else " "
        print("  %s field%-2d  %-12s -> %s" % (mark, fld, data.hex(), r))
        time.sleep(0.2)


if __name__ == "__main__":
    sys.exit(main())
