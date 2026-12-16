# -*- coding: utf-8 -*-
"""尝试用真实抓包数据构造登录握手。

已知：
  协议格式 = [00 00][type][body]
  真实会话魔数 = 9ebdb58c
  真实帧 payload = a6c61e 等

思路：
  用抓到的真实帧内容作为 body，配上 type，看是否有响应。
"""
import socket
import struct
import sys
import time

HOST, PORT = "101.43.19.60", 1863

# 真实抓包中的帧（去掉长度头）
REAL_FRAMES = [
    "9ebdb58ca6c61ea3e06666335be0",                  # 14字节 心跳
    "9ebdb58ce6e605a3e066c68755e0",                  # 14字节 技能
    "00000016" + "6626668c0643e166265046e09ebdb58c86e6",  # 带长度头
    "a3e066060443e09ebdb58ce6",                      # 部分
]


def pkt(ftype, body=b""):
    return b"\x00\x00" + bytes([ftype]) + body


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


def multi_test(label, packets, wait_each=0.8, final=2.0):
    """同一连接发多包。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(3)
    try:
        s.connect((HOST, PORT))
    except Exception:  # noqa: BLE001
        print("  %-30s 连接失败" % label)
        s.close()
        return
    results = []
    alive = True
    for i, p in enumerate(packets):
        if not alive:
            break
        try:
            s.sendall(p)
        except Exception:  # noqa: BLE001
            results.append("P%d:send_fail" % (i + 1))
            alive = False
            break
        s.settimeout(wait_each)
        try:
            d = s.recv(4096)
            if d:
                results.append("P%d:RESP(%s)" % (i + 1, d.hex()[:24]))
            else:
                results.append("P%d:closed" % (i + 1))
                alive = False
        except socket.timeout:
            results.append("P%d:silent" % (i + 1))
        except Exception:  # noqa: BLE001
            results.append("P%d:err" % (i + 1))
            alive = False
    if alive:
        s.settimeout(final)
        try:
            d = s.recv(4096)
            results.append("final:" + (d.hex()[:24] if d else "closed"))
        except socket.timeout:
            results.append("final:silent")
        except Exception:  # noqa: BLE001
            results.append("final:err")
    s.close()
    print("  %-30s %s" % (label, " | ".join(results)))


def main():
    print("=" * 76)
    print("用真实帧构造握手 %s:%d" % (HOST, PORT))
    print("=" * 76)

    # 1) 每种 type 配真实帧的 body
    print("\n【1】type 0x01 + 真实帧 body")
    for hx in REAL_FRAMES[:3]:
        body = bytes.fromhex(hx)
        for t in (0x01, 0x02, 0x03):
            r = probe(pkt(t, body), wait=1.0)
            mark = "★" if r.startswith("RESP") else (
                "○" if r == "SILENT" else "✗")
            print("  %s type=0x%02x body=%s.. (%2d字节) -> %s"
                  % (mark, t, hx[:16], len(body), r[:30]))
            time.sleep(0.15)

    # 2) 只用会话魔数作为 body
    print("\n【2】type 0x01 + 会话魔数 9ebdb58c")
    for t in (0x01, 0x02, 0x03, 0x10):
        r = probe(pkt(t, bytes.fromhex("9ebdb58c")), wait=1.0)
        print("  type=0x%02x body=9ebdb58c -> %s" % (t, r[:30]))
        time.sleep(0.15)

    # 3) 连续序列：先发小包探路，再发大包
    print("\n【3】序列测试（同一连接）")
    multi_test("type1空 → type1魔数 → type1帧",
               [pkt(0x01), pkt(0x01, bytes.fromhex("9ebdb58c")),
                pkt(0x01, bytes.fromhex(
                    "9ebdb58ca6c61ea3e06666335be0"))])
    multi_test("type0x10-0x13各一次",
               [pkt(0x10), pkt(0x11), pkt(0x12), pkt(0x13)])
    multi_test("真实帧序列",
               [pkt(0x01, bytes.fromhex(
                   "9ebdb58ca6c61ea3e06666335be0")),
                pkt(0x02, bytes.fromhex(
                   "9ebdb58ce6e605a3e066c68755e0"))])

    # 4) 每个 type 各发一次，看哪个有反应
    print("\n【4】1-31 每个 type 单独发（空 body），统计状态")
    from collections import Counter
    stat = Counter()
    for t in range(0x01, 0x20):
        r = probe(pkt(t), wait=0.5)
        stat[r[:10]] += 1
        time.sleep(0.08)
    print("  结果统计: %s" % dict(stat))


if __name__ == "__main__":
    sys.exit(main())
