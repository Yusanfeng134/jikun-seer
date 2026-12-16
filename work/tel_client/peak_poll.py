# -*- coding: utf-8 -*-
"""巅峰匹配 — 高频轮询版（复刻雷小伊的匹配节奏）。

实测雷小伊在匹配期的发送频率：
  45137（22B 帧）每 185ms 重发
  45139（26B 帧）每 188ms 重发
  心跳（14B/18B 帧）每 31-35ms

本客户端：
  1. 登录 + 恢复密钥
  2. 进巅峰 45137（发 1 次，等响应）
  3. 匹配 45139 高频重发（每 190ms）
  4. 同时高频重发 45137（每 185ms，如真实客户端）
  5. 非阻塞读，记录所有响应帧的到达时间

v2 (2026-11-24)：接入统一埋点 telemetry（C:\\pktcap\\client\\telemetry.py）。
  埋点位置：登录四段（token/网关/游戏服/init 帧）、密钥恢复质量、轮询节奏与
  抖动、响应帧命令直方图、早期断线 / 无回执（疑似禁赛）风险。
  输出：C:\\pktcap\\telemetry\\session_<时间>_peak_poll_<pid>.jsonl
  分析：python tel_report.py --latest

用法：
  python peak_poll.py [rounds]           正常跑（会联网、会刷新 token）
  python peak_poll.py --selfcheck        离线自检（不联网，模拟一轮完整流程）

环境变量：
  PEAK_FT_FILE          token 文件（默认 C:\\pktcap\\client\\fresh_token.json）
  PEAK_POLL_SECONDS     每轮轮询窗口秒数（默认 40）
  PEAK_BAN_NO_RX_SECONDS 无任何回执判「疑似被限制」的阈值秒（默认 8）
  SEER_TEL_DIR          埋点输出目录（默认 C:\\pktcap\\telemetry）
  SEER_TEL_LEVEL        =DEBUG 时额外落盘每次轮询 tick 明细
  TEL_SELFTEST_DIR      自检输出目录（默认系统临时目录）
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
# 本文件所在目录最后插入 => 最高优先级：部署前后都 import 同一份 telemetry，
# 也便于把本文件复制到别处做离线自检（不会误用 C:\pktcap\client 里的旧模块）。
if _HERE in sys.path:
    sys.path.remove(_HERE)
sys.path.insert(0, _HERE)

# telemetry 必须先 import：try_all_refresh / login 模块内部也会往 sys.path 插
# 路径，之后再 import 会命中 C:\pktcap\client 里的旧 telemetry。
from telemetry import open_tel                           # noqa: E402
from try_all_refresh import refresh                      # noqa: E402
from login import (build_login_frame, build_gateway_frame, parse_server_list,  # noqa: E402
                   recv_frame, LOGIN_BODY_TEMPLATE, GW_CMD_HELLO,
                   GW_CMD_TOKEN, GW_CMD_LIST)

FT = os.environ.get("PEAK_FT_FILE") or r"C:\pktcap\client\fresh_token.json"
DUID = "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"
KNOWN = {0: 0x2d, 1: 0x3e, 2: 0x00, 3: 0x00, 6: 0x36, 7: 0xc7, 8: 0xdb, 9: 0xcf}
HEXSET = set(b"0123456789abcdef")
SEER = json.load(open(r"C:\pktcap\semantics\seer_battle_full.json", encoding="utf-8"))
OFFS = {int(k): v for k, v in SEER["offs"].items()}
T = {f["cmd"]: f for f in SEER["frames"] if f["cmd"] in (45137, 45139, 2304, 45144)}

# 轮询节奏（实测雷小伊）
PERIOD_41 = 0.185
PERIOD_39 = 0.188
PERIOD_HB = 0.031

# 网关候选（原 peak_poll 实测可用列表）
GATEWAY_HOSTS = (r"101.35.140.183", r"101.34.70.151", r"111.229.168.25",
                 r"111.229.41.195", r"175.24.235.221", r"124.220.171.66")
GW_PORT = 1863

# 可覆盖参数（自检 / 实验用）
POLL_SECONDS = float(os.environ.get("PEAK_POLL_SECONDS", "40"))
GAME_LOGIN_TIMEOUT = float(os.environ.get("PEAK_GAME_LOGIN_TIMEOUT", "20"))
BAN_NO_RX_SECONDS = float(os.environ.get("PEAK_BAN_NO_RX_SECONDS", "8"))

# 便于离线自检替换（monkeypatch = 不联网跑完整流程）
REFRESH = refresh
CONNECT = socket.create_connection


def log(m):
    """控制台输出：GBK/cp936 控制台下 emoji 不可编码时降级为 '?'，绝不因日志崩溃。"""
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        try:
            enc = getattr(sys.stdout, "encoding", None) or "utf-8"
            sys.stdout.write(line.encode(enc, "replace").decode(enc) + "\n")
            sys.stdout.flush()
        except Exception:                               # noqa: BLE001
            pass
    except Exception:                                   # noqa: BLE001
        pass


# ────────────────────────────── 编解码（原始实现） ──────────────────────────────

def undiff(ct, off):
    m = len(ct)
    t = ct[m - off:] + ct[:m - off] if off else ct
    return bytes(((t[i + 1] << 3) & 0xFF) | (t[i] >> 5) for i in range(m - 1))


def dec(u, k):
    return bytes(u[i] ^ k[i % 10] for i in range(len(u)))


def enc(pt, key):
    n = len(pt)
    m = n + 1
    x = bytearray(m)
    for i in range(n):
        x[i] = pt[i] ^ key[i % 10]
    x[n] = 0
    t = bytearray(m)
    t[0] = (x[0] & 7) << 5
    for i in range(1, m - 1):
        t[i] = (((x[i] & 7) << 5) | (x[i - 1] >> 3)) & 0xFF
    t[m - 1] = x[m - 2] >> 3
    off = OFFS.get(m, 0)
    return bytes(t[off:] + t[:off]) if off else bytes(t)


def recover(f18):
    off = kb = None
    for o in range(18):
        u0 = undiff(f18[0], o)
        cand = {p: u0[p] ^ v for p, v in KNOWN.items()}
        if not all(c in HEXSET for c in cand.values()):
            continue
        ok = True
        for b in f18[1:5]:
            u = undiff(b, o)
            if any((u[p] ^ cand[p]) != v for p, v in KNOWN.items()):
                ok = False
                break
        if ok:
            off, kb = o, cand
            break
    if off is None:
        return None, None, None
    k0 = [0] * 10
    for p, v in kb.items():
        k0[p] = v
    unk = [i for i in range(10) if i not in kb]
    best = []
    for c1 in HEXSET:
        for c2 in HEXSET:
            k = list(k0)
            k[unk[0]] = c1
            k[unk[1]] = c2
            kk = bytes(k)
            ser = set()
            good = 0
            for b in f18:
                u = undiff(b, off)
                pt = dec(u, kk)
                if pt[:2] == b"\x2d\x3e" and int.from_bytes(pt[6:10], "big") == 0x36C7DBCF:
                    good += 1
                    ser.add(pt[10:14])
            if good >= len(f18) * 0.8:
                best.append((len(ser) == 1, good, kk, ser))
    best.sort(reverse=True, key=lambda x: (x[0], x[1]))
    if not best:
        return off, None, None
    return off, best[0][2], best[0][3]


def build_game_frame(cmd, body, key, sid, ser_low):
    pt = (b"\x2d\x31\x00\x00" + cmd.to_bytes(2, "big")
          + (0x36C7DBCF).to_bytes(4, "big")
          + (((sid << 16) | (ser_low & 0xFFFF))).to_bytes(4, "big") + body)
    ct = enc(pt, key)
    return (4 + len(ct)).to_bytes(4, "big") + ct


# ────────────────────────────── 帧切分 / 解码（埋点用） ──────────────────────────────

def split_frames(buf):
    """按 [4B 大端长度][body] 切帧，返回 (完整帧 body 列表, 剩余 buf)。"""
    frames = []
    pos = 0
    n = len(buf)
    while pos + 4 <= n:
        L = int.from_bytes(buf[pos:pos + 4], "big")
        if not (5 <= L <= 300000) or pos + L > n:
            break
        frames.append(buf[pos + 4:pos + L])
        pos += L
    return frames, buf[pos:]


def decode_body18(ct, key, off):
    """解 18 字节帧体（总长 22B 的帧）：返回 {cmd, body_hex, pt_hex} 或 None。

    解密模型与 recover() 一致：undiff(off) → XOR(key) → 明文；
    帧为 L==22 时只能解出这一种长度（其它长度的 offset 未知）。
    """
    if len(ct) != 18 or key is None or off is None:
        return None
    try:
        pt = dec(undiff(ct, off), key)
    except Exception:                                   # noqa: BLE001
        return None
    if len(pt) < 15 or pt[:2] != b"\x2d\x3e":
        return None
    return {"cmd": int.from_bytes(pt[4:6], "big"),
            "body_hex": pt[14:].hex(),
            "pt_hex": pt.hex()}


def _pct(vals, q):
    """百分位数（线性插值，0<=q<=100）。"""
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return round(s[0], 1)
    k = (len(s) - 1) * (q / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def _close_quietly(sock):
    if sock is None:
        return
    try:
        sock.shutdown(2)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


# ────────────────────────────── 阶段 1：token 刷新 ──────────────────────────────

def session_start(ft, tel):
    """刷新 token；失败抛 RuntimeError('token_refresh_fail: ...')。"""
    with tel.stage("token_refresh"):
        res, err = REFRESH(str(ft["uid"]), ft["refresh_token"], DUID,
                           ft.get("appid") or "20210906002")
        if not res:
            raise RuntimeError("token_refresh_fail: %s" % err)
    tel.event("login", "token_ok", uid=str(ft["uid"]),
              appid=str(res.get("appid") or ft.get("appid") or ""),
              token_prefix=str(res.get("token") or "")[:8],
              refresh_rotated=bool(res.get("refresh_token")))
    return res


# ────────────────────────────── 阶段 2：网关 + 服务器列表 ──────────────────────────────

def gateway_stage(ft, token, tel, connect=None):
    """连网关、hello/token/list 三轮握手、解析服务器列表。"""
    connect = connect or CONNECT
    with tel.stage("gateway"):
        gw = None
        fails = []
        for host in GATEWAY_HOSTS:
            t0 = time.time()
            try:
                gw = connect((host, GW_PORT), timeout=8)
                gw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                tel.event("login", "gateway_connect", host=host, ok=True,
                          ms=round((time.time() - t0) * 1000.0, 1))
                break
            except OSError as exc:
                fails.append("%s:%s" % (host, exc))
                tel.event("login", "gateway_connect", host=host, ok=False,
                          err=str(exc)[:120])
                continue
        if gw is None:
            raise RuntimeError("gateway_connect_fail: %s" % (fails[:2],))

        lr = None
        try:
            for cmd, with_token in ((GW_CMD_HELLO, False),
                                    (GW_CMD_TOKEN, True),
                                    (GW_CMD_LIST, True)):
                t0 = time.time()
                try:
                    gw.sendall(build_gateway_frame(
                        cmd, int(ft["uid"]), token if with_token else None))
                    rr = recv_frame(gw, 8)
                except OSError as exc:
                    raise RuntimeError("gateway_handshake_fail: %s" % exc) from exc
                tel.event("login", "gateway_frame", cmd=int(cmd),
                          got=rr is not None, bytes=len(rr) if rr else 0,
                          ms=round((time.time() - t0) * 1000.0, 1))
                if cmd == GW_CMD_LIST:
                    lr = rr
        finally:
            _close_quietly(gw)

        if not lr:
            raise RuntimeError("gateway_empty: 服务器列表响应为空")
        servers = parse_server_list(lr)
        tel.event("login", "server_list", count=len(servers), bytes=len(lr))
        if not servers:
            raise RuntimeError("server_list_empty: 列表响应解析出 0 个服务器")
        return servers


# ────────────────────────────── 阶段 3：游戏服登录 + init 帧 ──────────────────────────────

def game_login_stage(ft, token, servers, tel, connect=None):
    """连游戏服、发登录帧、收 init 帧（22B 帧体用于恢复会话密钥）。"""
    connect = connect or CONNECT
    with tel.stage("game_connect"):
        gs = None
        for ip, port in servers[:3]:
            t0 = time.time()
            try:
                gs = connect((ip, port), timeout=8)
                gs.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                tel.event("login", "game_connect", host=ip, port=int(port),
                          ok=True, ms=round((time.time() - t0) * 1000.0, 1))
                break
            except OSError as exc:
                tel.event("login", "game_connect", host=ip, port=int(port),
                          ok=False, err=str(exc)[:120])
                continue
        if gs is None:
            raise RuntimeError("game_connect_fail")

    t0 = time.time()
    try:
        with tel.stage("game_login"):
            gs.sendall(build_login_frame(int(ft["uid"]), token,
                                         LOGIN_BODY_TEMPLATE)[0])
            gs.settimeout(2.0)
            buf = b""
            f18 = []
            rx_frames = 0
            rx_bytes = 0
            while time.time() - t0 < GAME_LOGIN_TIMEOUT and len(f18) < 30:
                try:
                    chunk = gs.recv(262144)
                except socket.timeout:
                    continue
                except OSError as exc:
                    raise RuntimeError("game_login_recv_fail: %s" % exc) from exc
                if not chunk:
                    tel.event("login", "server_closed", phase="game_login",
                              at_s=round(time.time() - t0, 2))
                    break
                rx_bytes += len(chunk)
                buf += chunk
                frames, buf = split_frames(buf)
                for body in frames:
                    rx_frames += 1
                    if len(body) == 18:
                        f18.append(body)
            tel.event("login", "init_frames", count=len(f18),
                      rx_frames=rx_frames, rx_bytes=rx_bytes,
                      elapsed_ms=round((time.time() - t0) * 1000.0, 1))
            if len(f18) < 5:
                raise RuntimeError("init_frames_short: %d (<5)" % len(f18))
            return gs, f18
    except RuntimeError:
        _close_quietly(gs)
        raise


# ────────────────────────────── 阶段 4：密钥恢复 ──────────────────────────────

def recover_stage(f18, tel):
    """恢复会话密钥并记录质量；失败抛 RuntimeError('key_recover_fail')。"""
    t0 = time.time()
    with tel.stage("key_recovery"):
        off, key, sers = recover(f18)
        if key is None:
            raise RuntimeError("key_recover_fail: off=%s" % (off,))
    elapsed_ms = round((time.time() - t0) * 1000.0, 1)

    # 质量：用恢复出的 key/off 解码全部 init 帧，统计命中率
    good = 0
    for ct in f18:
        try:
            pt = dec(undiff(ct, off), key)
        except Exception:                               # noqa: BLE001
            continue
        if pt[:2] == b"\x2d\x3e" and int.from_bytes(pt[6:10], "big") == 0x36C7DBCF:
            good += 1
    tel.key_quality(off=(off if off is not None else -1), known=len(KNOWN),
                    decoded=good, total=len(f18), elapsed_ms=elapsed_ms)

    ser = list(sers)[0] if sers else b"\x00\x00\x00\x00"
    sid = int.from_bytes(ser[:2], "big")
    tel.event("key", "recovered", off=off, key_hex=key.hex(),
              sid="%04X" % sid, ser_count=len(sers), elapsed_ms=elapsed_ms)
    log("key=%s sid=0x%04X off=%d（恢复 %.0fms）" % (key.hex(), sid, off, elapsed_ms))
    return off, key, sid


# ────────────────────────────── 阶段 5：高频轮询 ──────────────────────────────

def poll_stage(gs, key, off, sid, tel, seconds=None):
    """高频轮询匹配窗口；返回统计 dict（供 main 判定与自检断言）。"""
    seconds = POLL_SECONDS if seconds is None else float(seconds)
    body37 = bytes.fromhex(T[45137]["body"]) if 45137 in T else bytes.fromhex("0c535754015000")
    body39 = bytes.fromhex(T[45139]["body"]) if 45139 in T else bytes.fromhex("0c53575401500004545a02")
    if isinstance(body37, str):
        body37 = bytes.fromhex(body37)
    if isinstance(body39, str):
        body39 = bytes.fromhex(body39)

    ser_low = 0x5400
    next41 = next39 = time.time()
    last_send = {"45137": None, "45139": None}
    gaps = {"45137": [], "45139": []}
    sent = {"45137": 0, "45139": 0}
    total_rx = 0
    rx_frames = 0
    rx_cmd_count = {}
    rx_tail = []                      # [(到达秒, 长度, 前16字节hex)]
    t_start = time.time()
    t_first_rx = None
    disconnect = ""
    buf = b""

    gs.setblocking(False)
    log("开始高频轮询：45137/185ms, 45139/188ms（窗口 %.1fs）" % seconds)
    last_report = t_start
    while True:
        elapsed = time.time() - t_start
        if elapsed >= seconds:
            break
        now = time.time()
        # 45137
        if now >= next41:
            ser_low = (ser_low + 0x37) & 0xFFFF
            try:
                gs.sendall(build_game_frame(45137, body37, key, sid, ser_low))
            except OSError as exc:
                disconnect = "send_error: %s" % exc
                tel.error("poll", "send_fail", cmd=45137, err=str(exc)[:120])
                break
            if last_send["45137"] is not None:
                gap_ms = (now - last_send["45137"]) * 1000.0
                gaps["45137"].append(gap_ms)
                tel.poll_tick("45137", gap_ms, PERIOD_41 * 1000.0)
            last_send["45137"] = now
            sent["45137"] += 1
            tel.cmd_sent(45137, body_hex=body37.hex(), size=4 + len(body37))
            next41 = now + PERIOD_41
        # 45139
        if now >= next39:
            ser_low = (ser_low + 0x37) & 0xFFFF
            try:
                gs.sendall(build_game_frame(45139, body39, key, sid, ser_low))
            except OSError as exc:
                disconnect = "send_error: %s" % exc
                tel.error("poll", "send_fail", cmd=45139, err=str(exc)[:120])
                break
            if last_send["45139"] is not None:
                gap_ms = (now - last_send["45139"]) * 1000.0
                gaps["45139"].append(gap_ms)
                tel.poll_tick("45139", gap_ms, PERIOD_39 * 1000.0)
            last_send["45139"] = now
            sent["45139"] += 1
            tel.cmd_sent(45139, body_hex=body39.hex(), size=4 + len(body39))
            next39 = now + PERIOD_39
        # 读取
        try:
            chunk = gs.recv(262144)
            if not chunk:
                disconnect = "server_closed"
                tel.event("poll", "disconnect", reason="server_closed",
                          at_s=round(elapsed, 2),
                          sent=sent["45137"] + sent["45139"], rx_bytes=total_rx)
                break
            total_rx += len(chunk)
            if t_first_rx is None:
                t_first_rx = time.time()
                tel.event("poll", "first_rx", at_s=round(elapsed, 2),
                          bytes=len(chunk), hex=chunk[:16].hex())
            rx_tail.append((round(elapsed, 3), len(chunk), chunk[:16].hex()))
            if len(rx_tail) > 10:
                rx_tail.pop(0)
            buf += chunk
            frames, buf = split_frames(buf)
            for body in frames:
                rx_frames += 1
                decoded = decode_body18(body, key, off)
                if decoded:
                    cmd = decoded["cmd"]
                    rx_cmd_count[cmd] = rx_cmd_count.get(cmd, 0) + 1
                    tel.cmd_recv(cmd, size=len(body) + 4,
                                 body_hex=decoded["body_hex"],
                                 pt_hex=decoded["pt_hex"],
                                 at_s=round(time.time() - t_start, 3))
        except BlockingIOError:
            pass
        except OSError as exc:
            disconnect = "recv_error: %s" % exc
            tel.error("poll", "recv_fail", err=str(exc)[:120])
            break
        # 每 5 秒报告一次（与原逻辑一致）
        if now - last_report >= 5:
            log("  [%.1fs] 已发 45137×%d 45139×%d 收到 %d 字节 %d 次"
                % (now - t_start, sent["45137"], sent["45139"],
                   total_rx, len(rx_tail)))
            last_report = now
            if total_rx > 500:
                log("  ★ 收到大量数据！")
                break
        time.sleep(0.002)

    duration = round(time.time() - t_start, 3)
    summary = {
        "seconds": duration,
        "sent_45137": sent["45137"],
        "sent_45139": sent["45139"],
        "target_ms_45137": round(PERIOD_41 * 1000.0, 1),
        "target_ms_45139": round(PERIOD_39 * 1000.0, 1),
        "gap_p50_45137": _pct(gaps["45137"], 50),
        "gap_p95_45137": _pct(gaps["45137"], 95),
        "gap_max_45137": round(max(gaps["45137"]), 1) if gaps["45137"] else None,
        "gap_p50_45139": _pct(gaps["45139"], 50),
        "gap_p95_45139": _pct(gaps["45139"], 95),
        "gap_max_45139": round(max(gaps["45139"]), 1) if gaps["45139"] else None,
        "rx_bytes": total_rx,
        "rx_frames": rx_frames,
        "rx_cmds": {str(k): v for k, v in sorted(rx_cmd_count.items())},
        "first_rx_s": (round(t_first_rx - t_start, 3) if t_first_rx else None),
        "disconnect": disconnect,
        "rx_tail": rx_tail[-5:],
    }
    tel.event("poll", "summary", **summary)

    # 风险启发式（依据 2026-11-24 实测：被限制账号 45137 在 ~6s 内无任何回执 → 探测超时）
    if t_first_rx is None and not disconnect and duration >= BAN_NO_RX_SECONDS:
        tel.banned_suspect("no_reply_after_45137", size=0,
                           duration_s=duration,
                           threshold_s=BAN_NO_RX_SECONDS)
        log("⚠ 轮询 %.1fs 无任何回执（阈值 %.1fs），疑似被限制/禁赛"
            % (duration, BAN_NO_RX_SECONDS))
    elif disconnect and total_rx == 0 and duration < 3.0:
        tel.banned_suspect("early_disconnect_no_reply", size=0,
                           disconnect_reason=disconnect, duration_s=duration)

    log("")
    log("结果: 发送 45137×%d, 45139×%d, 接收 %d 字节/%d 帧"
        % (sent["45137"], sent["45139"], total_rx, rx_frames))
    for i, (ts, ln, hx) in enumerate(rx_tail[:10]):
        log("  收[%d] +%.3fs %d 字节 %s" % (i, ts, ln, hx))
    return summary


# ────────────────────────────── 主流程 ──────────────────────────────

def _finish(tel, own):
    try:
        tel.summary()
    finally:
        if own:
            tel.close()


def main(rounds=3, tel=None):
    own_tel = tel is None
    tel = tel if tel is not None else open_tel("peak_poll", console=False)
    log("埋点输出: %s" % (tel.path or "(未启用)"))
    try:
        for r in range(1, rounds + 1):
            log("=" * 60)
            log("第 %d/%d 轮" % (r, rounds))
            tel.event("round", "start", round=r, rounds=rounds)
            ft = json.load(open(FT, encoding="utf-8-sig"))

            # --- token ---
            try:
                res = session_start(ft, tel)
            except RuntimeError as exc:
                log("刷新失败: %s" % exc)
                tel.error("round", "fail", round=r, reason=str(exc))
                tel.event("round", "end", round=r, ok=False, reason=str(exc))
                return 1
            token = bytes.fromhex(res["token"])
            json.dump({"uid": ft["uid"], "token": res["token"],
                       "refresh_token": res["refresh_token"] or ft["refresh_token"],
                       "appid": res["appid"], "duid": DUID,
                       "token_ts": res["token_ts"]},
                      open(FT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

            # --- 网关 / 游戏服 / 密钥 / 轮询 ---
            gs = None
            try:
                servers = gateway_stage(ft, token, tel)
                gs, f18 = game_login_stage(ft, token, servers, tel)
                off, key, sid = recover_stage(f18, tel)
                stats = poll_stage(gs, key, off, sid, tel)
            except RuntimeError as exc:
                reason = str(exc)
                log("本轮失败: %s" % reason)
                tel.error("round", "fail", round=r, reason=reason)
                tel.event("round", "end", round=r, ok=False, reason=reason)
                _close_quietly(gs)
                # 与原逻辑一致：token 失败已 return 1；其余失败继续下一轮
                time.sleep(2)
                continue
            finally:
                _close_quietly(gs)

            short = {k: stats.get(k) for k in
                     ("sent_45137", "sent_45139", "rx_bytes", "rx_frames",
                      "first_rx_s", "disconnect")}
            if stats["rx_bytes"] > 500:
                log("✅✅✅ 匹配可能有进展！")
                tel.event("round", "end", round=r, ok=True,
                          reason="rx_burst", **short)
                _finish(tel, own_tel)
                return 0
            tel.event("round", "end", round=r, ok=True,
                      reason=("disconnect" if stats["disconnect"] else "no_progress"),
                      **short)
            time.sleep(2)
        _finish(tel, own_tel)
        return 2
    finally:
        if own_tel:
            try:
                tel.close()
            except Exception:                               # noqa: BLE001
                pass


# ────────────────────────────── 离线自检（不联网） ──────────────────────────────

def _make_ct(cmd, body, key):
    """构造一个合法 22B 帧（18B 帧体），body 最多 3 字节。"""
    body = (body or b"")[:3].ljust(3, b"\x00")
    pt = (b"\x2d\x3e\x00\x00" + int(cmd).to_bytes(2, "big")
          + (0x36C7DBCF).to_bytes(4, "big")
          + (0x01005550).to_bytes(4, "big") + body)
    ct = enc(pt, key)
    return (len(ct) + 4).to_bytes(4, "big") + ct


class _FakeGateway:
    """网关假 socket：按请求命令返回 login.py 里的真实抓包样例。"""

    def __init__(self):
        self.buf = b""
        self.closed = False
        self._blocking = True

    def setsockopt(self, *a, **k):
        pass

    def settimeout(self, t):
        self._blocking = True

    def setblocking(self, flag):
        self._blocking = bool(flag)

    def sendall(self, data):
        from login import (GATEWAY_HELLO_RESP_SAMPLE, GATEWAY_TOKEN_RESP_SAMPLE,
                           GATEWAY_LIST_RESP_SAMPLE)
        cmd = int.from_bytes(data[5:9], "big")
        self.buf = {GW_CMD_HELLO: GATEWAY_HELLO_RESP_SAMPLE,
                    GW_CMD_TOKEN: GATEWAY_TOKEN_RESP_SAMPLE,
                    GW_CMD_LIST: GATEWAY_LIST_RESP_SAMPLE}.get(cmd, b"")

    def recv(self, n):
        if self.buf:
            out, self.buf = self.buf[:n], self.buf[n:]
            return out
        raise socket.timeout()

    def shutdown(self, how):
        self.closed = True

    def close(self):
        self.closed = True


class _FakeGame:
    """游戏服假 socket：登录回 init 帧，轮询期按脚本回包/断线。"""

    INIT_FRAMES = 30
    BURST_FRAMES = 28

    def __init__(self, key, scenario="happy"):
        self.key = key
        self.scenario = scenario
        self.buf = b""
        self.closed = False
        self.sent = []
        self._blocking = True
        self._poll_sends = 0
        self.disconnected = False
        self._login_sent = False

    def setsockopt(self, *a, **k):
        pass

    def settimeout(self, t):
        self._blocking = True

    def setblocking(self, flag):
        self._blocking = bool(flag)

    def sendall(self, data):
        self.sent.append(bytes(data))
        if not self._login_sent:
            self._login_sent = True
            from login import GAME_LOGIN_RESP_SAMPLE
            init = b"".join(self._make_ct(46046, b"\x00\x00\x00")
                            for _ in range(self.INIT_FRAMES))
            self.buf = GAME_LOGIN_RESP_SAMPLE + init
            return
        # 轮询期
        self._poll_sends += 1
        if self.scenario == "disconnect":
            if self._poll_sends >= 8:
                self.disconnected = True
                self.buf = b""
            return
        if self._poll_sends == 10:
            self.buf += self._make_ct(45139, b"\x09\x90\xce")
        if self._poll_sends == 40:
            self.buf += b"".join(self._make_ct(45139, b"\x09\x90\xce")
                                 for _ in range(self.BURST_FRAMES))

    def _make_ct(self, cmd, body):
        return _make_ct(cmd, body, self.key)

    def recv(self, n):
        if self.buf:
            out, self.buf = self.buf[:n], self.buf[n:]
            return out
        if self.disconnected:
            return b""
        if not self._blocking:
            raise BlockingIOError()
        raise socket.timeout()

    def shutdown(self, how):
        self.closed = True

    def close(self):
        self.closed = True


def _selftest():
    """离线自检：用假 socket/假 refresh 跑完 main() 全流程，验证埋点与报告。"""
    import glob
    import tempfile

    out_dir = os.environ.get("TEL_SELFTEST_DIR") or \
        os.path.join(tempfile.gettempdir(), "seer_tel_selftest")
    os.makedirs(out_dir, exist_ok=True)
    # 清掉上一次自检产物（只清本自检命名的文件，绝不动业务埋点）
    for old in glob.glob(os.path.join(out_dir, "session_*_selftest*")):
        try:
            os.remove(old)
        except OSError:
            pass

    fake_key = b"5a7aa9c0de"
    fake_ft = os.path.join(out_dir, "fake_fresh_token.json")
    json.dump({"uid": 916411792, "token": "00" * 16,
               "refresh_token": "selftest_refresh",
               "appid": "20210906002", "duid": DUID},
              open(fake_ft, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    checks = []

    def check(name, cond, detail=""):
        checks.append((name, bool(cond), detail))
        print("[%s] %s%s" % ("PASS" if cond else "FAIL", name,
                             ("  " + str(detail)) if detail else ""))

    def fake_refresh(uid, rt, duid, appid):
        return {"uid": str(uid), "token": "ab" * 16,
                "refresh_token": "rotated", "appid": appid,
                "duid": duid, "token_ts": int(time.time())}, None

    orig = (globals()["FT"], globals()["POLL_SECONDS"],
            globals()["BAN_NO_RX_SECONDS"], globals()["REFRESH"],
            globals()["CONNECT"])
    try:
        globals()["FT"] = fake_ft
        globals()["POLL_SECONDS"] = 6.0
        globals()["BAN_NO_RX_SECONDS"] = 0.5
        globals()["REFRESH"] = fake_refresh

        # --- 场景 A：正常收包（含命令解码 + rx 突发） ---
        fg = _FakeGame(fake_key, "happy")

        def fake_connect(addr, timeout=None):
            if addr[1] == GW_PORT:
                return _FakeGateway()
            return fg

        globals()["CONNECT"] = fake_connect

        tel_a = open_tel("peak_poll_selftest", out_dir=out_dir, console=False)
        rc_a = main(rounds=1, tel=tel_a)
        tel_a.close()
        check("场景A 返回码=0（收到大量数据）", rc_a == 0, "rc=%s" % rc_a)

        # --- 场景 B：轮询早期断线（疑似被限制） ---
        fb = _FakeGame(fake_key, "disconnect")

        def fake_connect_b(addr, timeout=None):
            if addr[1] == GW_PORT:
                return _FakeGateway()
            return fb

        globals()["CONNECT"] = fake_connect_b
        tel_b = open_tel("peak_poll_selftest_disconnect", out_dir=out_dir,
                         console=False)
        rc_b = main(rounds=1, tel=tel_b)
        tel_b.close()
        check("场景B 返回码=2（无进展/断线）", rc_b == 2, "rc=%s" % rc_b)
    finally:
        (globals()["FT"], globals()["POLL_SECONDS"],
         globals()["BAN_NO_RX_SECONDS"], globals()["REFRESH"],
         globals()["CONNECT"]) = orig

    # --- 校验场景 A 的 JSONL ---
    def load(path):
        evs = []
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line:
                evs.append(json.loads(line))
        return evs

    files_a = sorted(glob.glob(os.path.join(
        out_dir, "session_*_peak_poll_selftest_[0-9]*.jsonl")))
    files_b = sorted(glob.glob(os.path.join(
        out_dir, "session_*_peak_poll_selftest_disconnect_[0-9]*.jsonl")))
    ev_a = load(files_a[0]) if files_a else []
    ev_b = load(files_b[0]) if files_b else []
    check("场景A 有 JSONL 输出", bool(ev_a), os.path.basename(files_a[0]) if files_a else "无")
    check("场景B 有 JSONL 输出", bool(ev_b))

    def has(evs, stage, event, pred=None):
        for e in evs:
            if e.get("stage") == stage and e.get("event") == event:
                if pred is None or pred(e.get("data") or {}):
                    return True
        return False

    def stage_ok(evs, name):
        return has(evs, name, "stage_ok")

    for name in ("token_refresh", "gateway", "game_login", "key_recovery"):
        check("场景A 阶段计时 %s" % name, stage_ok(ev_a, name))
    check("场景A 有 key.recover 且命中率>=0.9",
          has(ev_a, "key", "recover", lambda d: float(d.get("rate") or 0) >= 0.9))
    check("场景A 有 poll.summary",
          has(ev_a, "poll", "summary", lambda d: int(d.get("sent_45137") or 0) > 0))
    check("场景A 45137 发送埋点 > 0",
          sum(1 for e in ev_a if e.get("stage") == "net" and e.get("event") == "cmd_sent") > 0)
    check("场景A 有解码后的 cmd_recv（22B 帧）",
          any(e.get("stage") == "net" and e.get("event") == "cmd_recv"
              and (e.get("data") or {}).get("size") == 22 for e in ev_a))
    check("场景A 有 session_end", has(ev_a, "sys", "session_end"))
    check("场景B 有 banned_suspect",
          has(ev_b, "guard", "banned_suspect"))
    check("场景B 有断线事件",
          has(ev_b, "poll", "disconnect"))

    # --- 报告工具渲染 ---
    try:
        import tel_report
        sessions = tel_report.load_sessions([files_a[0]]) if files_a else []
        text = tel_report.render(tel_report.summarize(sessions[0][1]) if sessions else {})
        ok_report = ("阶段耗时" in text) and ("建议" in text)
        print("")
        print("---------- tel_report 渲染（场景A） ----------")
        print(text)
        print("----------------------------------------------")
        check("tel_report 能渲染场景A", ok_report)
    except Exception as exc:                            # noqa: BLE001
        check("tel_report 能渲染场景A", False, repr(exc))

    passed = sum(1 for _, ok, _ in checks if ok)
    total = len(checks)
    print("")
    if passed == total:
        print("TEL SELFTEST PASS (%d/%d)" % (passed, total))
        return 0
    print("TEL SELFTEST FAIL (%d/%d)" % (passed, total))
    return 1


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        raise SystemExit(_selftest())
    _rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    raise SystemExit(main(_rounds))
