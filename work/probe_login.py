# -*- coding: utf-8 -*-
"""调试：刷新 token → 对指定服务器发起 1001 登录 → 打印所有 S2C TMF 帧（默认密钥）。"""
import json
import socket
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import flash_crypto  # noqa: E402
from try_all_refresh import refresh  # noqa: E402

RT = "7b6ba78b707d4a1191640eb130e3e933"
APPID = "20210906002"
UID = 919067599
DUID = "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"

LOGIN_BODY = bytes.fromhex(
    "bb449eef7d03847c57bc910d88d14a3e756e6b6e6f776e0000000000"
    "00000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000000000000000000000000001"
    "0000000100000001666c6173685f74616f6d65650000000000000000"
    "000000000000000000000000"
)


def recv_frames(sock, seconds, key=flash_crypto.KEY):
    sock.settimeout(0.5)
    buf = b""
    out = []
    t_end = time.time() + seconds
    while time.time() < t_end:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            continue
        except OSError as e:
            out.append(("OSError", str(e)))
            break
        if not chunk:
            out.append(("EOF", None))
            break
        buf += chunk
        while len(buf) >= 4:
            ln = int.from_bytes(buf[:4], "big")
            if not (5 <= ln <= 8 * 1024 * 1024):
                buf = buf[1:]
                continue
            if len(buf) < ln:
                break
            frame, buf = buf[:ln], buf[ln:]
            try:
                info = flash_crypto.unpack_frame(frame, key)
                out.append(("TMF", info))
            except Exception as e:
                out.append(("ERR", "%s len=%d" % (e, len(frame))))
    return out


def try_server(ip, port, token_hex, seconds=6.0):
    token = bytes.fromhex(token_hex)
    body = bytearray(LOGIN_BODY)
    body[0:16] = token
    frame, ck = flash_crypto.pack_frame(1001, UID, bytes(body), 0, flash_crypto.KEY)
    print("=" * 90)
    print("server %s:%d token=%s… login frame %d B ck=0x%X"
          % (ip, port, token_hex[:8], len(frame), ck))
    try:
        sock = socket.create_connection((ip, port), timeout=6.0)
    except OSError as e:
        print("  connect failed:", e)
        return
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.sendall(frame)
    t0 = time.time()
    frames = recv_frames(sock, seconds)
    try:
        sock.close()
    except OSError:
        pass
    for kind, v in frames:
        dt = time.time() - t0
        if kind == "TMF":
            print("  +? %-5s | ver=0x%02X cmd=%-6d uid=%-10d ck=%-12d body(%d)=%s"
                  % (kind, v["ver"], v["cmd"], v["uid"], v["ck"], len(v["body"]),
                     v["body"][:60].hex()))
        else:
            print("  %-5s | %s" % (kind, v))
    print("  frames=%d" % len(frames))


if __name__ == "__main__":
    targets = [(sys.argv[1], int(sys.argv[2]))] if len(sys.argv) > 2 else [
        ("101.35.207.167", 1233),
        ("101.43.19.60", 1240),
        ("124.220.171.66", 1267),
    ]
    for ip, port in targets:
        res, err = refresh(str(UID), RT, DUID, APPID)
        if not res:
            print("refresh failed:", err)
            sys.exit(1)
        try_server(ip, port, res["token"], seconds=7.0)
        time.sleep(1)
