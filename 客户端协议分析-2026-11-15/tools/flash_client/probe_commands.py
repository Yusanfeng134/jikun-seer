# -*- coding: utf-8 -*-
"""用新发现的协议格式进行完整的登录测试。

协议:
  [00 00] [type 1字节, 0x01-0x1F] [body 变长]

尝试：
  1. 每种 type 发送空 body，看是否有响应
  2. 猜测登录命令
  3. 探测响应
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863
UID = 919067599


def pkt(ftype, body=b""):
    return b"\x00\x00" + bytes([ftype]) + body


def test_type(ftype, body=b"", wait=1.0):
    """发送一个 type，返回响应。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
        s.sendall(pkt(ftype, body))
    except Exception:  # noqa: BLE001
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
    print("type 枚举测试（找有响应的命令）")
    print("=" * 76)

    # 1) 每种 type 空 body
    print("\n【1】每种 type，空 body")
    responsive = []
    for t in range(0x01, 0x20):
        r = test_type(t)
        if r.startswith("RESP"):
            responsive.append((t, r))
            print("  ★ type=0x%02x -> %s" % (t, r))
        elif r != "SILENT":
            print("  ✗ type=0x%02x -> %s" % (t, r))
        time.sleep(0.1)
    if not responsive:
        print("  （无响应，全部静默）")

    # 2) 带 uid 的 body
    print("\n【2】每种 type + uid (varint)")
    uid_varint = []
    v = UID
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            uid_varint.append(b | 0x80)
        else:
            uid_varint.append(b)
            break
    uid_body = bytes([0x08]) + bytes(uid_varint)   # field1 = uid
    print("  uid body: %s" % uid_body.hex())
    for t in range(0x01, 0x20):
        r = test_type(t, uid_body)
        if r.startswith("RESP"):
            print("  ★ type=0x%02x -> %s" % (t, r[:60]))
        time.sleep(0.1)

    # 3) 试不同的 body 结构
    print("\n【3】type=0x01 的不同 body")
    bodies = {
        "空": b"",
        "08 + uid": uid_body,
        "0a + len + uid字符串": bytes([0x0a, len(str(UID))]) + str(UID).encode(),
        "0a + len + 空": b"\x0a\x00",
        "全0 4字节": b"\x00\x00\x00\x00",
        "全0 8字节": b"\x00" * 8,
    }
    for label, body in bodies.items():
        r = test_type(0x01, body, wait=1.5)
        print("  %-24s (%2d字节) -> %s" % (label, len(body), r[:50]))
        time.sleep(0.15)


if __name__ == "__main__":
    sys.exit(main())
