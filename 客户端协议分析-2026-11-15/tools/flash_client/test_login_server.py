# -*- coding: utf-8 -*-
"""测试登录服（1863/1864）的握手行为。

登录服是入口，应该接受明文握手。
"""
import socket
import struct
import sys
import time

LOGIN_SERVERS = [
    ("101.43.19.60", 1863),
    ("101.43.19.60", 1864),
    ("111.229.85.11", 1863),
    ("124.220.171.66", 1863),
]


def probe(host, port, send=None, wait=2.0, label=""):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    out = []
    try:
        s.connect((host, port))
        out.append("连接成功")
    except Exception as e:  # noqa: BLE001
        return "%s:%d %s -> 连接失败 %s" % (host, port, label, e)

    # 先被动等待
    s.settimeout(1.5)
    try:
        d = s.recv(4096)
        if d:
            out.append("服务器主动发 %d 字节: %s" % (len(d), d[:64].hex()))
        else:
            out.append("服务器立即关闭")
    except socket.timeout:
        out.append("服务器未主动发送")

    if send:
        try:
            s.sendall(send)
            out.append("发送 %d 字节" % len(send))
            s.settimeout(wait)
            try:
                d = s.recv(4096)
                if d:
                    out.append("收到 %d 字节: %s" % (len(d), d[:64].hex()))
                else:
                    out.append("服务器关闭")
            except socket.timeout:
                out.append("超时无响应")
        except Exception as e:  # noqa: BLE001
            out.append("发送异常 %s" % e)
    s.close()
    return "%s:%d %s -> %s" % (host, port, label, " | ".join(out))


def main():
    print("=" * 74)
    print("登录服握手测试")
    print("=" * 74)

    for host, port in LOGIN_SERVERS:
        print()
        print("━" * 74)
        print("%s:%d" % (host, port))
        print("━" * 74)
        # 1) 只连接，不发
        print("  [1] 被动: %s" % probe(host, port, send=None))
        time.sleep(0.2)
        # 2) 发一个最小探测包（4字节）
        print("  [2] 发4字节: %s"
              % probe(host, port, send=b"\x00\x00\x00\x00", label="zero4"))
        time.sleep(0.2)
        # 3) 发 14 字节技能帧
        print("  [3] 发14字节: %s"
              % probe(host, port,
                      send=bytes.fromhex(
                          "9ebdb58ca6c61ea3e066c68755e0"),
                      label="frame14"))
        time.sleep(0.2)


if __name__ == "__main__":
    sys.exit(main())
