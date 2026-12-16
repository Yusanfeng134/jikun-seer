# -*- coding: utf-8 -*-
"""TMF 协议客户端（修正版 v2）—— 登录 + init 密钥派生 + 只读解码 / 帧重放。

关键结论（2026-11-22 实证）：
  * 游戏服连接全程是标准 TMF 协议（不存在独立的 2d31 游戏层）
  * S2C 1001 init body：前 4 字节 = userID；最后 4 字节 = seed
  * 会话密钥 key = MD5(str(int32(seed) ^ int32(userID)))[:10]（10 ASCII 字符）
  * 之后全部帧用该 key 加密；serial 初值 = S2C 1001 的 ck(result) 字段
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import flash_crypto  # noqa: E402
from try_all_refresh import refresh as refresh_token  # noqa: E402

DEFAULT_KEY = flash_crypto.KEY
RT = "7b6ba78b707d4a1191640eb130e3e933"
APPID = "20210906002"
DUID = "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"
UID = 919067599
GATEWAY_HOSTS = ("124.220.171.66", "101.43.19.60", "111.229.85.11", "101.35.207.167",
                 "111.229.168.25", "175.24.235.221", "101.35.140.183", "101.34.70.151",
                 "111.229.41.195")
GATEWAY_PORT = 1863
GATEWAY_URL = "https://seer-login-ip.61.com/unity-ip.txt"


def fetch_official_gateways():
    """从官方 61 网关列表 URL 拉取当前可用的 gateway ip:port 列表。"""
    try:
        import urllib.request
        txt = urllib.request.urlopen(GATEWAY_URL, timeout=5).read().decode("utf-8", "replace")
        hosts = []
        for part in txt.replace("\n", "|").split("|"):
            part = part.strip()
            if ":" in part:
                ip, port = part.rsplit(":", 1)
                try:
                    hosts.append((ip, int(port)))
                except ValueError:
                    pass
        return hosts
    except Exception:
        return []
GW_CMD_HELLO, GW_CMD_TOKEN, GW_CMD_LIST = 0x6F, 0x6D, 0x69
CMD_LOGIN = 1001

LOGIN_BODY_TEMPLATE = bytes.fromhex(
    "bb449eef7d03847c57bc910d88d14a3e756e6b6e6f776e000000000000"
    "0000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000001000000"
    "0100000001666c6173685f74616f6d6565000000000000000000000000"
    "0000000000000000"
)
assert len(LOGIN_BODY_TEMPLATE) == 124



IPv4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")


def log(msg, fh=None):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if fh:
        fh.write(line + "\n")
        fh.flush()


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def gateway_frame(cmd, token=None, uid=0x36C7DBCF):
    body = b"" if token is None else token + b"\x00\x00\x00\x00"
    total = 4 + 1 + 4 + 4 + 4 + len(body)
    return (total.to_bytes(4, "big") + b"\x31" + cmd.to_bytes(4, "big")
            + uid.to_bytes(4, "big") + (0).to_bytes(4, "big") + body)


def recv_frame(sock, timeout=6.0):
    sock.settimeout(timeout)
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            break
        except OSError:
            return None
        if not chunk:
            return None
        buf += chunk
        if len(buf) >= 4:
            ln = int.from_bytes(buf[:4], "big")
            if 5 <= ln <= 8 * 1024 * 1024 and len(buf) >= ln:
                return buf[:ln], buf[ln:]
    return None


def parse_server_list(frame):
    payload = frame[17:]
    servers = []
    seen = set()
    for m in re.finditer(rb"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})", payload):
        ip = m.group(1).decode()
        if not IPv4_RE.match(ip):
            continue
        pos = m.end()
        for skip in range(0, 4):
            p = pos + skip
            if p + 4 > len(payload):
                break
            port = int.from_bytes(payload[p:p + 4], "big")
            if 100 <= port <= 65535:
                if (ip, port) not in seen:
                    seen.add((ip, port))
                    servers.append((ip, port))
                break
    return servers


def gateway_handshake(token_hex, uid=0x36C7DBCF):
    token = bytes.fromhex(token_hex)
    last = None
    candidates = []
    for host in GATEWAY_HOSTS:
        candidates.append((host, GATEWAY_PORT))
    for ip, port in fetch_official_gateways():
        candidates.append((ip, port))
    seen = set()
    for host, port in candidates:
        if (host, port) in seen:
            continue
        seen.add((host, port))
        try:
            sock = socket.create_connection((host, port), timeout=6.0)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError as e:
            last = e
            continue
        try:
            sock.sendall(gateway_frame(GW_CMD_HELLO, uid=uid))
            recv_frame(sock, 6.0)
            sock.sendall(gateway_frame(GW_CMD_TOKEN, token, uid=uid))
            recv_frame(sock, 6.0)
            sock.sendall(gateway_frame(GW_CMD_LIST, token, uid=uid))
            r = recv_frame(sock, 6.0)
        finally:
            try:
                sock.close()
            except OSError:
                pass
        if not r:
            last = RuntimeError("list no response")
            continue
        servers = parse_server_list(r[0])
        if servers:
            return host, servers
        last = RuntimeError("no servers")
    raise RuntimeError("gateway failed: %s" % last)


# ────────────────────────── 登录 ──────────────────────────
class Session:
    def __init__(self, sock, uid, key, state, init_body, init_ck):
        self.sock = sock
        self.uid = uid
        self.key = key
        self.state = state
        self.init_body = init_body
        self.init_ck = init_ck
        self.s2c = []
        self.sent = []
        self.stop = threading.Event()
        self.lock = threading.Lock()


def game_login(token_hex, server, timeout=8.0, uid=UID):
    ip, port = server
    token = bytes.fromhex(token_hex)
    body = bytearray(LOGIN_BODY_TEMPLATE)
    body[0:16] = token
    frame, _ = flash_crypto.pack_frame(CMD_LOGIN, uid, bytes(body), 0, DEFAULT_KEY)
    sock = socket.create_connection((ip, port), timeout=6.0)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    t_send = time.time()
    sock.sendall(frame)
    buf = b""
    init = None
    frames = []
    t0 = time.time()
    sock.settimeout(0.5)
    while time.time() - t0 < timeout:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        while len(buf) >= 4:
            ln = int.from_bytes(buf[:4], "big")
            if not (5 <= ln <= 8 * 1024 * 1024):
                buf = buf[1:]
                continue
            if len(buf) < ln:
                break
            fr, buf = buf[:ln], buf[ln:]
            try:
                info = flash_crypto.unpack_frame(fr, DEFAULT_KEY)
            except Exception:
                continue
            if info["ver"] not in (0x3E, 0x31):
                continue
            frames.append(info)
            if info["cmd"] == CMD_LOGIN and len(info["body"]) > 1000:
                init = info
                break
        if init:
            break
    if init is None:
        sock.close()
        raise RuntimeError("no init (frames=%s)" % [(f["cmd"], len(f["body"])) for f in frames[:10]])
    ib = init["body"]
    uid = int.from_bytes(ib[0:4], "big")
    seed = int.from_bytes(ib[-4:], "big")
    x = s32(s32(seed) ^ s32(uid))
    key = hashlib.md5(str(x).encode()).hexdigest()[:10].encode()
    return Session(sock, uid, key, init["ck"], ib, init["ck"]), t_send


def rx_loop(sess, seconds):
    buf = b""
    t_end = time.time() + seconds
    sess.sock.settimeout(0.3)
    while not sess.stop.is_set() and time.time() < t_end:
        try:
            chunk = sess.sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        while len(buf) >= 4:
            ln = int.from_bytes(buf[:4], "big")
            if not (5 <= ln <= 8 * 1024 * 1024):
                buf = buf[1:]
                continue
            if len(buf) < ln:
                break
            fr, buf = buf[:ln], buf[ln:]
            try:
                info = flash_crypto.unpack_frame(fr, sess.key)
            except Exception:
                continue
            if info["ver"] != 0x3E:
                continue
            with sess.lock:
                sess.s2c.append(info)


def send_cmd(sess, cmd, body=b""):
    with sess.lock:
        frame, ck = flash_crypto.pack_frame(cmd, sess.uid, body, sess.state, sess.key)
        sess.state = ck
        sess.sock.sendall(frame)
        sess.sent.append((cmd, body, ck))
    return ck


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--read-only", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--template", default=r"E:\seer研究室\work\replay_template.json")
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=15.0)
    ap.add_argument("--server", default=None, help="ip:port（优先尝试）")
    args = ap.parse_args()

    logdir = r"E:\seer研究室\work\runtime_logs"
    os.makedirs(logdir, exist_ok=True)
    logpath = os.path.join(logdir, "tmf_%s.log" % time.strftime("%Y%m%d_%H%M%S"))
    fh = open(logpath, "w", encoding="utf-8")

    tpl = None
    if args.replay:
        tpl = json.load(open(args.template, encoding="utf-8"))
        log("template: server=%s key=%r frames=%d" % (tpl["server"], tpl["key"],
                                                     len(tpl["frames"])), fh)

    tried = []
    for attempt in range(4):
        res, err = refresh_token(str(UID), RT, DUID, APPID)
        if not res:
            log("refresh failed: %s" % err, fh)
            return 2
        token = res["token"]
        log("token#%d = %s…" % (attempt, token[:10]), fh)
        gw, servers = gateway_handshake(token)
        log("gateway=%s servers=%s" % (gw, servers[:8]), fh)
        cands = []
        if args.server:
            ip, port = args.server.rsplit(":", 1)
            cands.append((ip, int(port)))
        if tpl:
            ip, port = tpl["server"].rsplit(":", 1)
            cands.append((ip, int(port)))
        for s in servers:
            if s not in cands:
                cands.append(s)
        ok = False
        for server in cands[:8]:
            if server in tried and not args.server and not tpl:
                continue
            tried.append(server)
            # token 一次性：每换一个服务器重新刷新
            if server != cands[0]:
                res, err = refresh_token(str(UID), RT, DUID, APPID)
                if not res:
                    log("refresh failed: %s" % err, fh)
                    break
                token = res["token"]
            try:
                sess, t_send = game_login(token, server)
            except Exception as e:
                log("login %s:%d failed: %s" % (server[0], server[1], e), fh)
                continue
            log("✅ login ok %s:%d  init_body=%d uid=%d key=%r init_ck=0x%X"
                % (server[0], server[1], len(sess.init_body), sess.uid,
                   sess.key, sess.init_ck), fh)
            th = threading.Thread(target=rx_loop, args=(sess, args.seconds), daemon=True)
            th.start()
            ok = True
            break
        if not ok:
            continue

        time.sleep(0.25)
        if args.replay and tpl:
            frames = tpl["frames"]
            n = len(frames) if args.max_frames <= 0 else min(args.max_frames, len(frames))
            log("replay %d/%d frames (template dt from first C2S)" % (n, len(frames)), fh)
            t0 = time.time()
            tpl0 = frames[0]["dt_ms"] / 1000.0
            for i, f in enumerate(frames[:n]):
                due = t0 + (f["dt_ms"] - tpl0) / 1000.0
                delay = due - time.time()
                if delay > 0:
                    time.sleep(min(delay, 1.0))
                try:
                    ck = send_cmd(sess, f["cmd"], bytes.fromhex(f["body_hex"]))
                except OSError as e:
                    log("send failed at frame %d: %s" % (i, e), fh)
                    break
                log("  -> C2S #%-3d cmd=%-6d body=%-36s ck=0x%X"
                    % (i + 1, f["cmd"], f["body_hex"][:36], ck), fh)
        time.sleep(max(1.0, args.seconds - 0.3))
        sess.stop.set()
        th.join(timeout=3)
        try:
            sess.sock.close()
        except OSError:
            pass
        with sess.lock:
            s2c = list(sess.s2c)
            sent = list(sess.sent)
        from collections import Counter
        hist = Counter(x["cmd"] for x in s2c)
        log("session end: s2c=%d cmds=%s" % (len(s2c), dict(hist.most_common(20))), fh)
        for x in s2c[:60]:
            log("  <- cmd=%-6d body(%d)=%s" % (x["cmd"], len(x["body"]), x["body"][:60].hex()), fh)
        summary = {
            "server": "%s:%d" % server, "uid": sess.uid,
            "key": sess.key.decode(), "init_ck": sess.init_ck,
            "init_body": len(sess.init_body),
            "sent": [{"cmd": c, "body": b.hex(), "ck": k} for c, b, k in sent],
            "s2c": [{"cmd": x["cmd"], "body": x["body"].hex()} for x in s2c],
        }
        json.dump(summary, open(os.path.join(logdir, "summary_%s.json"
                                             % time.strftime("%Y%m%d_%H%M%S")), "w",
                                encoding="utf-8"), ensure_ascii=False, indent=1)
        log("log: %s" % logpath, fh)
        fh.close()
        return 0
    log("❌ all attempts failed", fh)
    fh.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
