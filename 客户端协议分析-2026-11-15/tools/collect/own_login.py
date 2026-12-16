"""自建客户端登录实验：用 token 走登录服 -> 拿游戏服地址。

流程（对照重聚抓包 + 官方客户端抓包）：
  1) POST account-co.61.com /v3/token/refresh  -> token(16 字节) + refresh_token
  2) 连登录服（seerh5login.61.com 返回的 IP:PORT）
  3) 发 C 105：17 字节头 + 16 字节 token + 4 字节 0
  4) 读 S2C 105（账号/角色数据）
  5) 发 C 106（重聚抓包：body = 0000004e 0000004e 00000000）
  6) 读 S2C 106 -> 游戏服 IP:PORT

用法：
    python own_login.py --refresh-token XXX
    python own_login.py --token <32位hex>
"""

from __future__ import annotations

import argparse
import binascii
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.parse

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from relay_checksum import next_checksum, split_frames   # noqa: E402


def log(*a):
    print(*a, flush=True)


def _extract_json(payload: bytes):
    """响应形如 `bb {json} 0`（十六进制长度前缀 + JSON + 尾），从第一个 { 开始解。"""
    i = payload.find(b"{")
    if i < 0:
        return None
    try:
        obj, _end = json.JSONDecoder().raw_decode(payload[i:].decode("utf-8", "ignore"))
        return obj
    except Exception:                                    # noqa: BLE001
        return None


def http_post(host, path, body: bytes):
    ctx = ssl.create_default_context()
    raw = socket.create_connection((host, 443), timeout=15)
    s = ctx.wrap_socket(raw, server_hostname=host)
    hdrs = {
        "Host": host,
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(body)),
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/100.0.4896.127 Safari/537.36"),
        "Accept": "*/*",
        "Origin": "https://seerh5login.61.com",
        "Referer": "https://seerh5login.61.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    req = "POST %s HTTP/1.1\r\n" % path
    req += "".join("%s: %s\r\n" % (k, v) for k, v in hdrs.items())
    req += "Connection: close\r\n\r\n"
    s.sendall(req.encode() + body)
    data = b""
    while True:
        c = s.recv(65536)
        if not c:
            break
        data += c
    s.close()
    head, _, payload = data.partition(b"\r\n\r\n")
    if b"transfer-encoding: chunked" in head.lower():
        out = b""
        rest = payload
        while rest:
            line, _, rest = rest.partition(b"\r\n")
            try:
                n = int(line.strip(), 16)
            except ValueError:
                break
            if n == 0:
                break
            out += rest[:n]
            rest = rest[n + 2:]
        payload = out
    return head.decode("latin1", "ignore"), payload


def refresh(uid, refresh_token, appid="20210906002",
            duid="tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"):
    body = urllib.parse.urlencode({
        "appid": appid, "uid": uid, "duid": duid,
        "refresh_token": refresh_token,
    }).encode()
    _head, payload = http_post("account-co.61.com", "/v3/token/refresh", body)
    data = _extract_json(payload)
    if not data:
        log("token 刷新响应无法解析:", payload[:200])
        return None
    if data.get("result") != 0:
        log("token 刷新返回错误:", data)
        return None
    return data["data"]


def build_frame(cmd, body, uid, state=None):
    total = 17 + len(body)
    chk = 0 if state is None else next_checksum(state, cmd, body)
    return (total.to_bytes(4, "big") + bytes([0x31]) + cmd.to_bytes(4, "big")
            + uid.to_bytes(4, "big") + chk.to_bytes(4, "big") + body)


def read_frames(s, seconds=4.0):
    s.settimeout(0.8)
    buf = b""
    end = time.time() + seconds
    while time.time() < end:
        try:
            c = s.recv(65536)
        except socket.timeout:
            continue
        except Exception:                                # noqa: BLE001
            break
        if not c:
            break
        buf += c
    frames, _tail = split_frames(buf)
    return frames, buf


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", default="919067599")
    ap.add_argument("--refresh-token", default="")
    ap.add_argument("--token", default="")
    ap.add_argument("--login-host", default="123.207.190.90")
    ap.add_argument("--login-port", type=int, default=3003)
    args = ap.parse_args(argv)

    uid_int = int(args.uid)
    token_hex = args.token
    if not token_hex:
        if not args.refresh_token:
            log("需要 --token 或 --refresh-token")
            return 1
        info = refresh(args.uid, args.refresh_token)
        if not info:
            return 2
        token_hex = info["token"]
        log("拿到 token=%s expire=%ss refresh_token=%s"
            % (token_hex, info.get("expire"), info.get("refresh_token")))

    token_bytes = bytes.fromhex(token_hex)
    log("token 字节: %s (%d B)" % (binascii.hexlify(token_bytes).decode(), len(token_bytes)))

    log("连登录服 %s:%d ..." % (args.login_host, args.login_port))
    try:
        s = socket.create_connection((args.login_host, args.login_port), timeout=8)
    except Exception as e:                               # noqa: BLE001
        log("连接失败:", e)
        return 3

    body105 = token_bytes + (0).to_bytes(4, "big")
    f105 = build_frame(105, body105, uid_int, state=0)
    log("发送 C105: %s" % binascii.hexlify(f105[:21]).decode())
    s.sendall(f105)
    frames, buf = read_frames(s, 4.5)
    log("收到 %d 帧（原始 %d 字节）" % (len(frames), len(buf)))
    for (off, total, _v, cmd, chk) in frames[:6]:
        body = buf[off + 17:off + total]
        log("   S2C cmd=%-6d len=%-5d chk=%-6d body=%s"
            % (cmd, total, chk, binascii.hexlify(body[:32]).decode()))
    if not frames:
        log("无响应 -> 105 协议推测有误（或 token 已被使用）")
        s.close()
        return 4

    body106 = (78).to_bytes(4, "big") + (78).to_bytes(4, "big") + (0).to_bytes(4, "big")
    s.sendall(build_frame(106, body106, uid_int, state=None))
    log("发送 C106")
    frames2, buf2 = read_frames(s, 4.5)
    log("收到 %d 帧" % len(frames2))
    for (off, total, _v, cmd, chk) in frames2[:8]:
        body = buf2[off + 17:off + total]
        log("   S2C cmd=%-6d len=%-5d body=%s" % (cmd, total,
                                                 binascii.hexlify(body[:56]).decode()))
        m = re.search(rb"(\d{1,3}(?:\.\d{1,3}){3})", body)
        if m:
            tail = body[m.end():m.end() + 4]
            port = int.from_bytes(tail, "big") if len(tail) == 4 else 0
            log("   >>> 游戏服: %s 端口=%d" % (m.group(1).decode(), port))
    s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
