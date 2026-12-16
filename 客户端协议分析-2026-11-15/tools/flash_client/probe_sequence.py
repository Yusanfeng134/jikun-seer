# -*- coding: utf-8 -*-
"""测试：持续发送数据，看服务器何时响应/断开。

关键问题：单字段后 SILENT，是因为「等待更多数据」还是「已完整但无响应」？
方法：发完单字段后过一段时间再发，看是否还能继续。
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863


def test_sequence(label, packets, wait_between=0.5, final_wait=3.0):
    """依次发送多个包，观察每步的反应。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
    except Exception as e:  # noqa: BLE001
        print("  %-30s 连接失败: %s" % (label, e))
        s.close()
        return
    print("  %-30s" % label)
    alive = True
    for i, pkt in enumerate(packets):
        if not alive:
            break
        try:
            s.sendall(pkt)
        except Exception as e:  # noqa: BLE001
            print("    包%d 发送失败: %s" % (i + 1, e))
            alive = False
            break
        s.settimeout(wait_between)
        try:
            d = s.recv(4096)
            if d:
                print("    包%d 发送后 -> 响应 %d 字节: %s"
                      % (i + 1, len(d), d[:40].hex()))
            else:
                print("    包%d 发送后 -> 服务器关闭" % (i + 1))
                alive = False
        except socket.timeout:
            print("    包%d 发送后 -> 静默" % (i + 1))
        except Exception as e:  # noqa: BLE001
            print("    包%d 异常: %s" % (i + 1, e))
            alive = False

    # 最后再等
    if alive:
        s.settimeout(final_wait)
        try:
            d = s.recv(4096)
            if d:
                print("    最终 -> 响应 %d 字节: %s" % (len(d), d[:60].hex()))
            else:
                print("    最终 -> 关闭")
        except socket.timeout:
            print("    最终 -> 仍然静默（连接保持）")
        except Exception as e:  # noqa: BLE001
            print("    最终 -> %s" % e)
    s.close()


def main():
    print("=" * 76)
    print("序列发送测试 %s:%d" % (HOST, PORT))
    print("=" * 76)

    print("\n【A】单字段后继续发不同内容")
    test_sequence("发08 01，再发08 02", [b"\x08\x01", b"\x08\x02"])

    print("\n【B】分批发送一个多字节字段（拆开）")
    test_sequence("拆开发 0a 05 6162636465",
                  [b"\x0a\x05", b"abcde"])

    print("\n【C】一次性发完整 protobuf")
    test_sequence("完整 0a 05 abcde",
                  [b"\x0a\x05abcde"])

    print("\n【D】发送常见游戏握手（猜测）")
    test_sequence("0a 04 0001 0002", [b"\x0a\x04\x00\x01\x00\x02"])

    print("\n【E】发送 login 相关")
    # 猜测: field1 = 账号(string)
    acct = b"919067599"
    msg = bytes([0x0a, len(acct)]) + acct
    test_sequence("field1=%r" % acct.decode(), [msg])

    print("\n【F】账号 + 密码")
    msg = (bytes([0x0a, len(acct)]) + acct
           + bytes([0x12, 4]) + b"test")
    test_sequence("field1=账号 field2=密码", [msg])

    print("\n【G】空消息")
    test_sequence("空", [b""])


if __name__ == "__main__":
    sys.exit(main())
