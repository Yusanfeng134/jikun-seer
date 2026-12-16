"""赛尔号自建客户端核心：换 token → 选服 → 登录 → 进巅峰 → BP → 战斗。

已验证的协议（详见 自建客户端-协议打通记录-2026-11-17.md）：
  1. POST account-co.61.com /v3/token/refresh  (需要 Origin/Referer=newseer.61.com)
     -> token(32hex, 一次性) + refresh_token
  2. GET seerh5login.61.com/online_gate -> 网关地址   (备用)
     GET seer-login-ip.61.com/unity-ip.txt -> 登录服列表 (备用)
  3. 游戏服：C 1001 (525B 模板, 前 16 字节=token) -> S2C 1001 (角色数据)
  4. 进巅峰：C 45137 body=00000001 00000002
  5. BP：S2C 45144(空体) -> C 45144 = 8×BE32 [阶段][模式][上下文][5槽]
  6. 开战：S2C 2404 -> C 2404
  7. 出招：S2C 47341 -> C 2405(BE32 技能ID) / C 2407(BE32 catchTime)
"""

from __future__ import annotations
import paths  # noqa: E402

import binascii
import glob
import json
import os
import select
import socket
import ssl
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from relay_checksum import RESET_CMDS, next_checksum, split_frames   # noqa: E402

CFG = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "capture", "seer_auth.json")
TEMPLATE_OLD = paths.runtime_file("login_1001.bin")
TEMPLATE_NEW = paths.runtime_file("login_1001_new.bin")
TEMPLATE = TEMPLATE_NEW if os.path.exists(TEMPLATE_NEW) else TEMPLATE_OLD

C_HEARTBEAT, C_TIME = 1002, 41228
C_JOIN, C_BP, C_READY, C_SKILL, C_SWITCH = 45137, 45144, 2404, 2405, 2407
S_JOIN, S_MATCH, S_BP, S_READY = 45137, 45141, 45144, 2404
S_TURN, S_START, S_BUFF, S_RESULT, S_END = 47341, 2504, 2595, 2505, 2506

SERVER_CANDIDATES = [
    ("111.229.168.25", 1212), ("101.43.76.68", 1221), ("101.34.70.151", 1222),
    ("101.34.70.151", 1211), ("49.235.76.189", 1212), ("106.54.168.193", 1212),
    ("101.35.140.183", 1212), ("111.229.41.195", 1212),
]


def load_cfg(path=CFG):
    """读取凭据：优先 DPAPI 加密存储，兼容旧明文。"""
    try:
        import secure_store
        cfg = secure_store.load()
        if cfg:
            return cfg
    except Exception:                                # noqa: BLE001
        pass
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


MERGE_ON_SAVE = True          # 保存时与已有配置合并，避免丢字段（license 等）


def save_cfg(cfg, path=""):
    """保存凭据：DPAPI 加密（删除明文）。

    path 为空 -> 写默认活动槽 seer_auth.enc（单号场景）。
    path 非空 -> 写回该号自己的文件 <path>.enc（多号场景），绝不串到活动槽。

    多号必须分文件保存：refresh_token 是一次性轮换的，
    若多号都写活动槽，会互相覆盖、把真号凭据毁掉（2026-11-19 实际发生过）。
    """
    cfg = {k: v for k, v in (cfg or {}).items() if not str(k).startswith("_")}
    target = path or ""
    try:
        import secure_store
        if MERGE_ON_SAVE:
            try:
                old = secure_store.load(path=target) or {}
            except Exception:                        # noqa: BLE001
                old = {}
            merged = {k: v for k, v in old.items() if not str(k).startswith("_")}
            merged.update(cfg)
            cfg = merged
        if secure_store.save(cfg, path=target):
            return
    except Exception:                                # noqa: BLE001
        pass
    plain = (target + ".json") if target else CFG
    os.makedirs(os.path.dirname(plain), exist_ok=True)
    with open(plain, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- token
def refresh_token(cfg, timeout=15):
    """用 refresh_token 换新 token。返回 (token, err)。"""
    host = "account-co.61.com"
    body = ("appid=%s&uid=%s&duid=%s&refresh_token=%s"
            % (cfg.get("appid", "20210906002"), cfg["uid"], cfg["duid"],
               cfg["refresh_token"])).encode()
    hdrs = {
        "Host": host,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Content-Length": str(len(body)),
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/100.0.4896.127 Safari/537.36"),
        "Origin": "https://newseer.61.com",
        "Referer": "https://newseer.61.com/",
        "Cookie": "taomee-sdk-duid=%s; TMACMAIN_V3=75mikjo502fka691j6cinf91ef" % cfg["duid"],
    }
    req = ("POST /v3/token/refresh HTTP/1.1\r\n"
           + "".join("%s: %s\r\n" % (k, v) for k, v in hdrs.items())
           + "Connection: close\r\n\r\n")
    try:
        ctx = ssl.create_default_context()
        s = ctx.wrap_socket(socket.create_connection((host, 443), timeout=timeout),
                            server_hostname=host)
        s.sendall(req.encode() + body)
        data = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
        s.close()
    except Exception as e:                               # noqa: BLE001
        return None, "网络错误: %s" % e
    payload = data.split(b"\r\n\r\n", 1)[-1]
    i = payload.find(b"{")
    if i < 0:
        return None, "响应异常: %s" % payload[:120]
    try:
        obj, _ = json.JSONDecoder().raw_decode(payload[i:].decode("utf-8", "ignore"))
    except Exception:                                    # noqa: BLE001
        return None, "解析失败: %s" % payload[:120]
    if obj.get("result") != 0:
        return None, "接口返回错误: %s" % obj
    data_obj = obj.get("data") or {}
    tok = data_obj.get("token")
    new_rt = data_obj.get("refresh_token")
    if new_rt and new_rt != cfg.get("refresh_token"):
        cfg["refresh_token"] = new_rt
        # 该号自己的凭据文件（多号场景下必须写回本源，否则会串到活动槽丢号）
        _own = str(cfg.get("_file") or "")
        if _own.endswith(".enc"):
            _own = _own[:-4]
        elif _own.endswith(".json"):
            _own = _own[:-5]
        if not cfg.get("_no_global_save"):
            save_cfg(cfg, path=_own)
        # 校验轮换结果确实落盘（否则下次登录必失败）
        try:
            import secure_store
            back = (secure_store.load(path=_own) or {}).get("refresh_token") if _own \
                else (load_cfg() or {}).get("refresh_token")
            if back != new_rt:
                print("[warn] 凭据轮换写入校验失败 path=%r" % _own, flush=True)
        except Exception:                            # noqa: BLE001
            pass
    return tok, None


# ---------------------------------------------------------------- 客户端
class SeerClient:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.uid = int(cfg["uid"])
        # 本源凭据文件（多号时写回自己，不串活动槽）
        _own = str((cfg or {}).get("_file") or "")
        if _own.endswith(".enc"):
            _own = _own[:-4]
        elif _own.endswith(".json"):
            _own = _own[:-5]
        self._own_path = _own
        self.log = log
        self.template = open(TEMPLATE, "rb").read()
        self.sock = None
        self.buf = b""
        self.state = 0
        self.logged_in = False
        self.token = None
        self.server = None
        self.stop_flag = False
        self.stats = {"matches": 0, "turns": 0, "bp": 0}

    # -------- 发送
    def send(self, cmd, body=b""):
        chk = next_checksum(self.state, cmd, body)
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + cmd.to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + body)
        self.sock.sendall(frame)
        self.state = chk
        return frame

    # -------- 登录
    def _fresh_token(self):
        """配置里有 2 小时内抓到的 token 就直接用。"""
        tok = (self.cfg or {}).get("token")
        ts = int((self.cfg or {}).get("token_ts") or 0)
        if tok and ts and (time.time() - ts) < 6600:
            return tok
        return None

    def login(self, timeout=8):
        tok = self._fresh_token()
        err = None
        if tok:
            self.log("使用抓包 token（免刷新）")
        else:
            tok, err = refresh_token(self.cfg)
        if not tok:
            return False, err
        self.token = tok
        self.log("已换新 token: %s…" % tok[:8])

        # 优先上次成功的服务器，然后遍历候选
        cands = []
        _pref = self.cfg.get("preferred_server")
        if _pref:
            try:
                cands.insert(0, (str(_pref[0]), int(_pref[1])))
            except Exception:                        # noqa: BLE001
                pass
        if self.cfg.get("last_server") and not _pref:
            cands.append(tuple(self.cfg["last_server"]))
        cands += [c for c in SERVER_CANDIDATES if c not in cands]

        for host, port in cands:
            try:
                ok, msg = self._try_login(host, port, timeout)
            except Exception as e:                       # noqa: BLE001
                ok, msg = False, str(e)
            if ok:
                self.server = (host, port)
                self.cfg["last_server"] = [host, port]
                save_cfg(self.cfg, path=self._own_path)
                self.logged_in = True
                self.log("登录成功: %s:%d" % (host, port))
                return True, None
            self.log("  %s:%d 失败（%s）" % (host, port, msg))
        return False, "所有候选服务器都失败"

    def _try_login(self, host, port, timeout=8):
        body = bytearray(self.template[17:])
        body[0:16] = bytes.fromhex(self.token)
        chk = next_checksum(0, 1001, bytes(body))
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + (1001).to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + bytes(body))
        s = socket.create_connection((host, port), timeout=timeout)
        s.sendall(frame)
        s.settimeout(3.0)
        data = b""
        try:
            while True:
                c = s.recv(262144)
                if not c:
                    break
                data += c
                frames, _t = split_frames(data)
                if any(cmd == 1001 and total > 1000 for (_o, total, _v, cmd, _k) in frames):
                    break
                if len(data) > 8 * 1024 * 1024:
                    break
        except socket.timeout:
            pass
        frames, _t = split_frames(data)
        big = [t for (_o, t, _v, c, _k) in frames if c == 1001 and t > 1000]
        if not big:
            s.close()
            return False, "无完整登录数据"
        # 复用这条连接
        self.sock = s
        self.buf = b""          # data 已消费
        self.state = next_checksum(0, 1001, bytes(body))
        self.buf = data[len(b"".join(b"")):]
        return True, None

    # -------- 收包
    def poll(self, timeout=0.3):
        """返回 [(cmd, body, chk)]。"""
        if not self.sock:
            return []
        try:
            r, _w, _x = select.select([self.sock], [], [], timeout)
        except Exception:                                # noqa: BLE001
            return []
        if not r:
            return []
        try:
            chunk = self.sock.recv(262144)
        except BlockingIOError:
            return []
        except Exception:                                # noqa: BLE001
            self.buf = b""
            raise
        if not chunk:
            raise ConnectionError("服务端关闭连接")
        self.buf += chunk
        frames, tail = split_frames(self.buf)
        items = [(cmd, self.buf[off + 17:off + total], chk)
                 for (off, total, _v, cmd, chk) in frames]
        self.buf = tail
        # 关键：收到重置类命令的响应时，校验链以响应 @13 为新种子
        for _cmd, _body, _chk in items:
            if _cmd in RESET_CMDS:
                self.state = _chk
        return items

    def close(self):
        try:
            if self.sock:
                self.sock.close()
        except Exception:                                # noqa: BLE001
            pass
        self.sock = None
        self.logged_in = False
