"""模板登录：用抓到的 1001 帧做模板，替换 token，重算校验字，直连游戏服。

依据（已实测）：
  - 首帧校验字：state=0 -> chk = next_checksum(0, 1001, body)，对抓包帧 100% 命中
  - 1001 body 前 16 字节疑似 token 的二进制形式（32 位 hex 解码）

用法：
  python template_login.py --host 101.34.70.151 --port 1222 --token 12f4b2ab...
  python template_login.py --host ... --port ... --token ... --keep-token   # 不替换，原样重放
"""

from __future__ import annotations

import argparse
import binascii
import os
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from relay_checksum import next_checksum, split_frames   # noqa: E402
from seerproto import commands                          # noqa: E402

TEMPLATE = r"C:\pktcap\login_1001.bin"


def build(template: bytes, token_hex: str | None):
    body = bytearray(template[17:])
    if token_hex:
        tb = bytes.fromhex(token_hex)
        if len(tb) != 16:
            raise SystemExit("token 必须是 32 位 hex（16 字节）")
        body[0:16] = tb
    chk = next_checksum(0, 1001, bytes(body))
    total = 17 + len(body)
    return (total.to_bytes(4, "big") + bytes([0x31]) + (1001).to_bytes(4, "big")
            + template[9:13] + chk.to_bytes(4, "big") + bytes(body))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token", default="")
    ap.add_argument("--template", default=TEMPLATE)
    ap.add_argument("--seconds", type=float, default=8.0)
    args = ap.parse_args(argv)

    template = open(args.template, "rb").read()
    frame = build(template, args.token or None)
    print("模板 %d 字节 -> 发 %d 字节, token=%s, chk=%d"
          % (len(template), len(frame), (args.token or "(原样)"),
             int.from_bytes(frame[13:17], "big")))

    try:
        s = socket.create_connection((args.host, args.port), timeout=8)
    except Exception as e:                               # noqa: BLE001
        print("连接失败:", e)
        return 1

    s.sendall(frame)
    print("已发送，读取响应…")
    s.settimeout(1.0)
    buf = b""
    end = time.time() + args.seconds
    got = []
    while time.time() < end:
        try:
            c = s.recv(65536)
        except socket.timeout:
            continue
        except Exception as e:                           # noqa: BLE001
            print("接收异常:", e)
            break
        if not c:
            print("服务端关闭连接")
            break
        buf += c
        frames, _tail = split_frames(buf)
        for (off, total, _v, cmd, _chk) in frames:
            if (off, total, cmd) in [(g[0], g[1], g[2]) for g in got]:
                continue
            got.append((off, total, cmd))
            body = buf[off + 17:off + total]
            print("  S2C cmd=%-6d %-22s len=%-6d head=%s"
                  % (cmd, commands.name_of(cmd) or "?", total,
                     binascii.hexlify(body[:28]).decode()))
    s.close()
    if not got:
        print("\n结果：无响应 -> 该 token/模板不被接受")
        return 2
    print("\n结果：收到 %d 个 S2C 帧" % len(got))
    return 0


if __name__ == "__main__":
    sys.exit(main())
