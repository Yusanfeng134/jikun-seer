# -*- coding: utf-8 -*-
"""测试 Unity token 能否用于 Flash 版。

Unity token: 3aad69976c80587f640c988ceec435c6
Flash 服务器: 101.43.19.60:1863 / 101.35.207.167:1273

尝试把 token 以各种格式发送给 Flash 服务器。
"""
import socket
import struct
import sys
import time

TOKEN = "3aad69976c80587f640c988ceec435c6"
UID = "919067599"
UID_INT = 919067599

TARGETS = [
    ("101.43.19.60", 1863),
    ("101.35.207.167", 1273),
]


def probe(host, port, data, wait=2.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(4)
    try:
        s.connect((host, port))
        s.sendall(data)
    except Exception as e:  # noqa: BLE001
        s.close()
        return "FAIL:" + str(e)[:25]
    s.settimeout(wait)
    try:
        d = s.recv(4096)
        s.close()
        return ("RESP:" + d.hex()[:60]) if d else "CLOSED"
    except socket.timeout:
        s.close()
        return "SILENT"
    except Exception as e:  # noqa: BLE001
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
        return "ERR:" + str(e)[:25]


def varint(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def main():
    tok_bytes = TOKEN.encode()
    uid_str = UID.encode()

    # 构造各种格式
    candidates = {}

    # A. protobuf: field1=uid(varint), field2=token(string)
    candidates["pb f1=uid f2=token"] = (
        b"\x08" + varint(UID_INT)
        + bytes([0x12, len(tok_bytes)]) + tok_bytes)

    # B. protobuf: field1=token(string), field2=uid
    candidates["pb f1=token f2=uid"] = (
        bytes([0x0a, len(tok_bytes)]) + tok_bytes
        + b"\x10" + varint(UID_INT))

    # C. protobuf: field1=uid string, field2=token
    candidates["pb f1=uidstr f2=token"] = (
        bytes([0x0a, len(uid_str)]) + uid_str
        + bytes([0x12, len(tok_bytes)]) + tok_bytes)

    # D. [4字节长度][protobuf]
    pb = candidates["pb f1=uid f2=token"]
    candidates["len4 + pb"] = struct.pack(">I", len(pb) + 4) + pb

    # E. [2字节长度][protobuf]
    candidates["len2 + pb"] = struct.pack(">H", len(pb) + 2) + pb

    # F. 原始 token 字符串
    candidates["raw token"] = tok_bytes

    # G. uid:token 文本
    candidates["uid:token"] = ("%s:%s" % (UID, TOKEN)).encode()

    # H. JSON
    import json
    candidates["json"] = json.dumps(
        {"uid": UID_INT, "token": TOKEN}).encode()

    # I. [0000][type][protobuf]
    candidates["0000 01 + pb"] = b"\x00\x00\x01" + pb

    # J. 仅 token（带长度）
    candidates["len2 + token"] = (
        struct.pack(">H", len(tok_bytes) + 2) + tok_bytes)

    for host, port in TARGETS:
        print("\n" + "━" * 74)
        print("%s:%d" % (host, port))
        print("━" * 74)
        for label, data in candidates.items():
            r = probe(host, port, data, wait=1.5)
            icon = "★" if r.startswith("RESP") else (
                "○" if r == "SILENT" else "✗")
            print("  %s %-24s (%3d字节) -> %s"
                  % (icon, label, len(data), r[:40]))
            time.sleep(0.2)


if __name__ == "__main__":
    sys.exit(main())
