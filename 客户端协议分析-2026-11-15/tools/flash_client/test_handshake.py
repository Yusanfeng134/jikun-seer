# -*- coding: utf-8 -*-
"""测试各种握手格式，找出服务器能接受的第一帧。

要点：
  1. 从 TCP 层看，客户端第一个发送的字节序列是什么
  2. 可能不带长度头，可能是纯原始字节
  3. 可能需要先发一个探测包
"""
import socket
import struct
import sys
import time

HOST = "101.35.207.167"
PORT = 1273


def try_payload(label, data, wait=2.0, read_first=False):
    """尝试发送数据，返回服务器响应或断开信息。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
    except Exception as e:  # noqa: BLE001
        return "%s: 连接失败 %s" % (label, e)

    result = []
    if read_first:
        s.settimeout(1.0)
        try:
            d = s.recv(4096)
            result.append("先收到 %d 字节: %s" % (len(d), d[:32].hex()))
        except socket.timeout:
            result.append("服务器未主动发送")

    try:
        s.sendall(data)
        result.append("已发送 %d 字节" % len(data))
    except Exception as e:  # noqa: BLE001
        result.append("发送失败: %s" % e)
        s.close()
        return "%s: %s" % (label, " | ".join(result))

    s.settimeout(wait)
    try:
        d = s.recv(4096)
        if d:
            result.append("收到响应 %d 字节: %s" % (len(d), d[:48].hex()))
        else:
            result.append("服务器关闭连接")
    except socket.timeout:
        result.append("超时无响应（连接保持）")
    except Exception as e:  # noqa: BLE001
        result.append("接收异常: %s" % e)
    finally:
        s.close()
    return "%s: %s" % (label, " | ".join(result))


def main():
    print("=" * 70)
    print("握手格式测试 - %s:%d" % (HOST, PORT))
    print("=" * 70)

    tests = [
        # (标签, 数据, 是否先读)
        ("空连接", b"", True),

        ("带长度头 [len4]+14字节",
         struct.pack(">I", 18) + bytes.fromhex(
             "9ebdb58ca6c61ea3e066c68755e0"), True),

        ("不带长度头 14字节",
         bytes.fromhex("9ebdb58ca6c61ea3e066c68755e0"), True),

        ("2字节长度头 + 14字节",
         struct.pack(">H", 16) + bytes.fromhex(
             "9ebdb58ca6c61ea3e066c68755e0"), True),

        ("4字节小端长度 + 14字节",
         struct.pack("<I", 18) + bytes.fromhex(
             "9ebdb58ca6c61ea3e066c68755e0"), True),

        ("原始 4 字节会话",
         bytes.fromhex("9ebdb58c"), True),

        ("26字节回合帧 带长度",
         struct.pack(">I", 30) + bytes.fromhex(
             "a3e066060443e09ebdb58ce6067fe6262f1a26e6ef8d86e62606"),
         True),

        ("猜测: 协议版本握手",
         struct.pack(">I", 8) + struct.pack(">I", 1), True),

        ("猜测: 2字节0 + 长度2字节",
         b"\x00\x00" + struct.pack(">H", 16) + bytes.fromhex(
             "9ebdb58ca6c61ea3e066c68755e0"), True),
    ]

    for label, data, read_first in tests:
        r = try_payload(label, data, wait=1.5, read_first=read_first)
        print("\n%-28s" % label)
        print("  %s" % r)
        time.sleep(0.3)


if __name__ == "__main__":
    sys.exit(main())
