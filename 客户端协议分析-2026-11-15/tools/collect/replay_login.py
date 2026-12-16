"""会话复用验证：把抓到的官方客户端登录帧（C 1001）从我们自己的连接发出去。

目的：判断"能否用官方客户端的会话建立我们自己的连接"。
  成功 -> 我们自己就是客户端，BP/战斗可以自主发包（不必再点 UI）
  失败 -> 说明会话与连接/IP 绑定或是一次性 token，只能走登录协议或 MITM token

用法：
    python replay_login.py [--host 101.34.70.151] [--port 1222]
"""

from __future__ import annotations

import argparse
import binascii
import os
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

from relay_checksum import split_frames  # noqa: E402
from seerproto import battle_fsm, commands  # noqa: E402

FRAME_PATH = r"C:\pktcap\login_1001.bin"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--frame", default=FRAME_PATH)
    ap.add_argument("--seconds", type=float, default=8.0)
    args = ap.parse_args(argv)

    if not os.path.exists(args.frame):
        print("找不到登录帧文件:", args.frame)
        return 1
    frame = open(args.frame, "rb").read()
    print("登录帧 %d 字节, cmd=%d, uid=%d, chk=%d"
          % (len(frame), int.from_bytes(frame[5:9], "big"),
             int.from_bytes(frame[9:13], "big"),
             int.from_bytes(frame[13:17], "big")))

    host = args.host
    port = args.port
    if not host or not port:
        # 从最近抓包里推断（默认用已知地址）
        host, port = "101.34.70.151", 1222
        print("未指定地址，使用抓包时的地址 %s:%d" % (host, port))

    try:
        s = socket.create_connection((host, port), timeout=6)
    except Exception as e:                                   # noqa: BLE001
        print("连接失败:", e)
        return 1

    print("已连接 %s:%d，发送登录帧…" % (host, port))
    s.sendall(frame)

    s.settimeout(1.0)
    buf = b""
    deadline = time.time() + args.seconds
    got = []
    while time.time() < deadline:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            continue
        except Exception as e:                               # noqa: BLE001
            print("接收异常:", e)
            break
        if not chunk:
            print("服务端关闭了连接")
            break
        buf += chunk
        frames, _tail = split_frames(buf)
        for (off, total, ver, cmd, chk) in frames:
            body = buf[off + 17:off + total]
            got.append((cmd, total, body[:24]))
            print("  S2C cmd=%-6d %-22s len=%-5d %s"
                  % (cmd, commands.name_of(cmd) or "?", total,
                     binascii.hexlify(body[:24]).decode()))
        # 不提前退出：登录后服务端还会推大量数据（角色、地图、精灵等）

    s.close()
    if not got:
        print("\n结论：没有收到任何服务端响应 -> 会话复用失败（可能是一次性 token 或与连接绑定）")
        return 2
    print("\n结论：收到 %d 帧响应 -> 会话可能可复用，需要进一步验证业务可用性" % len(got))
    return 0


if __name__ == "__main__":
    sys.exit(main())
