# -*- coding: utf-8 -*-
"""赛尔号 Flash 巅峰 3v3/6v6 对战机器人（TMF + BP + 出招），事件驱动。

流程（已用 11 局真实对局抓包校对）：
  登录 1001 → 派生 key → 发 init 命令帧 → 45137 进巅峰 → 45139 匹配
  → 收到 45139/45141 得到对手 uid → 41635 查对手 → 45143 匹配成功
  → 45144 BP 三轮（禁对手 N 只；我方选 3 只）→ 2404 ready → 2504 开战
  → 2505 回合结算驱动 2405 出招；卡住则 2407 换宠 → 2506 战斗结束

用法:
  python battle_bot.py --execute --mode 1 [--seconds 150] [--dry-run-disconnect-after 999]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from collections import Counter

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto  # noqa: E402
import tmf_client as C  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

LOG_DIR = r"E:\seer研究室\work\runtime_logs"
SYSTEM_INFO = b"0" * 200 + b"WIN 34,0,0,155" + b"0" * 35   # 250B (Capabilities.version)
#: 完整初始化（40001 系统信息 / 1022 校验）：真实客户端会发，但实测在部分服务器上
#: 与我们的精简 init 组合会触发断线，默认关闭，可用 --full-init 开启。
FULL_INIT = False
FAST_ENTRY = False
QUEUE_KA = False   # 排队保活帧（41206/45963/41228/1002）：实测会阻止匹配，默认关闭
INIT_BURST = 0     # 登录后、进巅峰前额外发送的官方风格帧数量（0=只发原有 8 帧）
INIT_BURST_KIND = "mix"  # mix=混合查询；hb=只发 1002/41228 心跳
STAGED_INIT = False  # 分阶段 init：先回放官方登录序列里的“账号无关”基础帧
STAGED_KIND = "full"
REPLAY_INIT = ""    # 真实客户端世界活动回放（flash_init_seq.json）
HANDSHAKE = False   # 登录后补发真实客户端的 1009/1011/1016 会话校验握手
WORLD_LOAD = False  # 登录后加载世界数据
FLASH_WARMUP = False  # Flash 进巅峰前预热帧
FLASH_LOAD = False    # 进场加载用 Flash 客户端序列
PEAK_FIELD_OVERRIDE = 0
FIELD_SCAN = None   # 列表：匹配阶段循环切换 45137 第二字段
MODE_SCAN = None    # 列表：配合 FIELD_SCAN 交替切换 45139 的 mode
SCAN_MODES = None   # 非 None 时：匹配阶段循环切换 45139 的 mode 值
SEM_SEQ = False     # 复刻 capture_sem 的完整 BP/加载节奏
LOAD_STYLE = "full" # full=9414/2441 全套；minimal=只回 2404；invite=先回 2403 再回 2404

#: 主号 919067599 实测对战队伍（来自 16:29 真实 11 连战）：catchTime -> 出招技能ID
SMALL_BATTLE_TEAM = [
    (0x6A2ECBB3, 0x2711),
    (0x6AF01B45, 0x964E),
    (0x6AF01B46, 0x966C),
]

MAIN_BATTLE_TEAM = [
    (0x6A093F5D, 0x9205),
    (0x6A0A890A, 0x798C),
    (0x6A0BB258, 0x9204),
    (0x6A0A7BFC, 0x7A04),
    (0x6A1915E5, 0x76A8),
    (0x6A2C50B3, 0x7C64),
]
QUERY46046 = bytes.fromhex(
    "000000120001e77f000040f1000040f200000cea00000ceb00000cec00000ced00000cef"
    "00000cf200000cfb0001e7800001e7810001e7760001e7770001e77e0001895100003c5500001b00")


def u32(b, i):
    return int.from_bytes(b[i:i + 4], "big")


def pack_u32(*vals):
    return b"".join(int(v & 0xFFFFFFFF).to_bytes(4, "big") for v in vals)


def pad8(*vals):
    vals = list(vals)
    vals += [0] * (8 - len(vals))
    return pack_u32(*vals)


class BattleBot:
    def __init__(self, logfh, mode=1, max_seconds=150.0, tag=""):
        self.fh = logfh
        self.mode = mode
        self.max_seconds = max_seconds
        self.tag = tag
        self.sess = None
        self.uid = 0
        self.key = b""
        self.pets = []
        self.opp_uid = None
        self.opp_pets = []
        self.phase = "login"
        self.turn = 0
        self.active_idx = 0
        self.next_pet_idx = 1
        self.last_rx = time.time()
        self.last_action = time.time()
        self.battle_active = False
        self.skill = None
        self.ended = False
        self._buf = b""
        self.events = []
        self.summary = {}
        self.bp_stage = 0
        self.last_bp_t = 0.0
        self.banned_pets = []
        self.battle_team = []
        self.loading_started = False

    def log(self, msg):
        line = "[%s]%s %s" % (time.strftime("%H:%M:%S"), self.tag, msg)
        print(line, flush=True)
        self.fh.write(line + "\n")
        self.fh.flush()

    # ───────── 网络 ─────────
    def connect(self, token, prefer=None):
        gw, servers = C.gateway_handshake(token, uid=self.uid)
        if prefer:
            try:
                ip, port = prefer.rsplit(":", 1)
                pref = (ip, int(port))
                servers = [pref] + [x for x in servers if x != pref]
                self.log("  优先服务器: %s" % prefer)
            except Exception:
                pass
        self.log("gateway=%s servers=%s" % (gw, servers[:6]))
        last = None
        for server in servers[:6]:
            try:
                sess, t_send = C.game_login(token, server, uid=self.uid)
            except Exception as e:
                last = e
                self.log("login %s:%d failed: %s" % (server[0], server[1], e))
                continue
            self.sess = sess
            self.uid = sess.uid
            self.key = sess.key
            self.last_rx = self.last_action = time.time()
            self.log("✅ login %s:%d uid=%d key=%r init_body=%d init_ck=0x%X"
                     % (server[0], server[1], sess.uid, sess.key,
                        len(sess.init_body), sess.init_ck))
            end, pets = parse_pet_segments(sess.init_body)
            self.pets = pets
            self.log("my pets(%d): %s" % (len(pets),
                                          [("%08X" % p["catchTime"]) for p in pets[:8]]))
            return True
        raise RuntimeError("all login failed: %s" % last)

    def send(self, cmd, body=b""):
        ck = C.send_cmd(self.sess, cmd, body)
        self.last_action = time.time()
        self.log("  -> C2S %-6d %s ck=0x%X" % (cmd, body.hex()[:48], ck))
        return ck

    def recv_one(self, timeout=0.5):
        try:
            self.sess.sock.settimeout(timeout)
            chunk = self.sess.sock.recv(65536)
        except socket.timeout:
            return None
        except OSError:
            return ("__closed__", b"")
        if not chunk:
            return ("__closed__", b"")
        self._buf += chunk
        while len(self._buf) >= 4:
            ln = int.from_bytes(self._buf[:4], "big")
            if not (5 <= ln <= 8 * 1024 * 1024):
                self._buf = self._buf[1:]
                continue
            if len(self._buf) < ln:
                return None
            fr, self._buf = self._buf[:ln], self._buf[ln:]
            try:
                info = flash_crypto.unpack_frame(fr, self.key)
            except Exception:
                continue
            if info["ver"] != 0x3E:
                continue
            self.last_rx = time.time()
            return (info["cmd"], info["body"])
        return None

    # ───────── 对手宠物解析（S2C 41635）─────────
    @staticmethod
    def parse_opp_pets(body):
        cands = []
        for i in range(0, len(body) - 16, 4):
            v = u32(body, i)
            if not (0x50000000 <= v <= 0x7FFFFFFF):
                continue
            b4 = u32(body, i + 4)
            lvl = u32(body, i + 12)
            if 1 <= b4 <= 20 and 1 <= lvl <= 100:
                cands.append((i, v, lvl))
        # 优先 100 级（巅峰宠），去重保序
        seen = set()
        top, other = [], []
        for _, v, lvl in cands:
            if v in seen:
                continue
            seen.add(v)
            (top if lvl == 100 else other).append({"catchTime": v, "level": lvl})
        return top + other

    # ───────── BP ─────────
    def build_bp(self):
        six_v6 = False          # 实测 6v6（全天开放）也是「禁3只 + 选3只」，与 mode2 的 3v3 相同
        bans_n = min(self.mode + 1, 3)
        bans = [p["catchTime"] for p in self.opp_pets[:bans_n]]
        banned = set(self.banned_pets)
        picks = []
        # 优先用 init body 解析出的本号真实宠物（今天抓包证实：非本号宠物会被服务器静默拒绝）
        team = []
        for _p in self.pets:
            _sk = 0
            for _s in _p.get("skills") or []:
                if _s:
                    _sk = _s
                    break
            team.append((_p["catchTime"], _sk))
        # 后备：固定阵容仅用于补足
        if self.uid == 919067599:
            team += list(MAIN_BATTLE_TEAM)
        elif self.uid == 916411792:
            team += list(SMALL_BATTLE_TEAM)
        _seen = set()
        team2 = []
        for _ct, _sk in team:
            if _ct in _seen:
                continue
            _seen.add(_ct)
            team2.append((_ct, _sk))
        team = team2
        need = 3
        # 真实抓包（2026-11-23 07:50 小号 3v3）的选宠顺序：
        #   stage2=633F9261, stage3=62C2418F,633F9269 —— 这组是被服务器接受的合法阵容
        _REAL_PICKS = [0x633F9261, 0x62C2418F, 0x633F9269]
        _by_ct = {ct: sk for ct, sk in team}
        for _ct in _REAL_PICKS:
            if _ct in _by_ct and _ct not in banned and len(picks) < need:
                picks.append((_ct, _by_ct[_ct]))
        for ct, sk in team:
            if len(picks) >= need:
                break
            if ct in banned or ct in [p for p, _ in picks]:
                continue
            picks.append((ct, sk))
        if len(bans) < bans_n:
            self.log("⚠ BP 对手宠物不足 bans=%d/%d" % (len(bans), bans_n))
        if len(picks) < 3:
            self.log("⚠ BP 我方可用宠物不足 picks=%d" % len(picks))
        self.battle_team = picks   # [(catchTime, skill)]
        opp = self.opp_uid or 0
        stage2 = pad8(2, self.mode, opp, picks[0][0])
        stage3_vals = [p[0] for p in picks[1:]]
        stage3 = pad8(3, self.mode, opp, *stage3_vals)
        return [pad8(1, self.mode, opp, *bans), stage2, stage3]

    def cur_skill(self):
        if getattr(self, "battle_team", None):
            idx = min(self.active_idx, len(self.battle_team) - 1)
            sk = self.battle_team[idx][1]
            return sk or 0x2711
        if not self.pets:
            return 0x2711
        p = self.pets[min(self.active_idx, len(self.pets) - 1)]
        for s in p["skills"]:
            if s:
                return s
        return 0x2711

    def open_peak_panel(self):
        """复刻官方进队前“打开巅峰面板”(47342/47343)，老项目实测有效。"""
        try:
            self.send(47342)
            time.sleep(0.4)
            self.send(47343)
            time.sleep(0.6)
            self.log("  已打开巅峰面板(47342/47343)")
        except OSError:
            pass

    def _my_catchtimes(self):
        cts = []
        for p in self.pets or []:
            ct = p.get("catchTime") or 0
            if ct:
                cts.append(ct)
        return cts

    def _send_45963(self, ct):
        self.send(45963, (2).to_bytes(4, "big") + (1).to_bytes(4, "big") + int(ct).to_bytes(4, "big"))

    def queue_enter_burst(self):
        """45139 后官方首屏连发：41206/45963/1002/41228（老项目逆向，实测官方节奏）。"""
        try:
            cts = self._my_catchtimes()
            def _41206():
                self.send(41206, (1).to_bytes(4, "big") + (0x415).to_bytes(4, "big"))
            _41206()
            for ct in cts[:2]:
                self._send_45963(ct)
            _41206()
            for ct in cts[2:4]:
                self._send_45963(ct)
            self.send(1002)
            self.send(41228, int(time.time()).to_bytes(4, "big"))
            for ct in cts[4:8]:
                self._send_45963(ct)
            self.send(1002)
            self.send(41228, int(time.time()).to_bytes(4, "big"))
            for ct in cts[8:11]:
                self._send_45963(ct)
            self.log("  [enter-burst] 已发官方首屏节奏（41206/45963/1002/41228）")
        except OSError:
            pass

    def queue_keepalive(self):
        """排队期保活：45963 实体查询/41206/1002/41228/43706 轮转（老项目实测）。"""
        try:
            cts = self._my_catchtimes()
            n = getattr(self, "_ka_seq", 0)
            self._ka_seq = n + 1
            k = n % 5
            if k in (0, 1) and cts:
                self._send_45963(cts[n % len(cts)])
            elif k == 2:
                self.send(41206, (1).to_bytes(4, "big") + (0x415).to_bytes(4, "big"))
            elif k == 3:
                self.send(1002)
                self.send(41228, int(time.time()).to_bytes(4, "big"))
            else:
                self.send(43706)
        except OSError:
            pass

    def hb_set(self, note=""):
        """真实客户端在 BP 后/等待开战时反复发送的心跳+时间同步组：
        4475 / 4047 / 41080 / 2707 / 9134（capture_final & capture_sem 实测均有）。"""
        try:
            self.send(4475, bytes.fromhex("00061ae500061d0a00000002"))
            self.send(4047)
            self.send(41080, bytes.fromhex("00000ff6"))
            self.send(2707, bytes.fromhex("00004e2c"))
            self.send(9134)
            time.sleep(0.1)
            self.send(4475, bytes.fromhex("0016e3600016e74700000002"))
            if note:
                self.log("  [HB] 心跳组已发 %s" % note)
        except OSError:
            pass

    def battle_load(self):
        """S2C 2501/2503 后的进场加载握手 —— 严格复刻真实客户端抓包（2026-11-23 07:50:50）。

        真实序（相对 S2C 2503）：
          40002(oppUid,0x0ceb) → 9414 → 46046{1,0cef} → 40002(oppUid,0x0ceb)
          → 46046{1,0ced} → 46046{5,0cec,0cf2,0cea,0ceb,0x189fb} → 9414 → 43706
          → 2051(oppUid) → [等 S2C 2404(oppUid)] → 2441(0x36) → 2404 → [S2C 2394+2504]
        """
        if self.loading_started:
            return
        self.loading_started = True
        self.phase = "loading"
        self.ready_sent = False
        opp = self.opp_uid or 0
        self.log("  ⏳ 开始进场加载握手")
        try:
            if FLASH_LOAD:
                # Flash 客户端进场序列（2026-11-21 capture_action 15:24:00 实测）
                self.log("  [flash-load] 9414 → 40002(opp,0xceb) → 9414 → 43706 → 2051(opp) → 2441(0x0a)")
                self.send(9414)
                time.sleep(0.05)
                if opp:
                    self.send(40002, opp.to_bytes(4, "big") + bytes.fromhex("00000ceb"))
                time.sleep(0.05)
                self.send(9414)
                time.sleep(0.05)
                self.send(43706)
                time.sleep(0.05)
                if opp:
                    self.send(2051, opp.to_bytes(4, "big"))
                time.sleep(0.08)
                self.send(2441, (0x0A).to_bytes(4, "big"))
                self.sub_0a = False
                return
            if opp:
                self.send(40002, opp.to_bytes(4, "big") + bytes.fromhex("00000ceb"))
            time.sleep(0.05)
            self.send(9414)
            time.sleep(0.05)
            self.send(46046, bytes.fromhex("0000000100000cef"))
            time.sleep(0.05)
            if opp:
                self.send(40002, opp.to_bytes(4, "big") + bytes.fromhex("00000ceb"))
            time.sleep(0.05)
            self.send(46046, bytes.fromhex("0000000100000ced"))
            time.sleep(0.05)
            self.send(46046, bytes.fromhex("0000000500000cec00000cf200000cea00000ceb000189fb"))
            time.sleep(0.03)
            self.send(9414)
            time.sleep(0.03)
            self.send(43706)
            time.sleep(0.05)
            if opp:
                self.send(2051, opp.to_bytes(4, "big"))
        except OSError as e:
            self.log("  加载握手发送失败: %s" % e)

    # ───────── 主循环 ─────────
    def world_load(self, t0=None):
        """顺序加载世界数据（真实客户端登录后行为，2026-11-23 验证可用）。"""
        t0 = t0 if t0 is not None else time.time()
        def _wait_cmd(_cmd, _timeout=6.0):
            _got = 0
            _end = time.time() + _timeout
            while time.time() < _end:
                rr = self.recv_one(0.3)
                if rr is None:
                    continue
                _c, _b = rr
                if _c == "__closed__":
                    return -1, _got
                self.events.append((round(time.time() - t0, 2), _c, _b.hex()))
                _got += 1
                if _c == _cmd:
                    return 1, _got
            return 0, _got

        try:
            self.log("  [world-load] 顺序加载世界数据（2303→4047→4475→2301×宠物）")
            _steps = [(2303, "00000000000003e8"), (4047, ""),
                      (4475, "00061ae500061d0a00000002")]
            _steps += [(2301, p["catchTime"].to_bytes(4, "big").hex())
                       for p in (self.pets or [])]
            # 打开巅峰面板（真实客户端在匹配前必做；2026-11-23 验证这些帧对 1248 安全）
            _steps += [(47342, ""), (47343, ""), (47309, ""),
                       (47334, ""), (47335, "")]
            _ok = True
            for _cmd, _hex in _steps:
                self.send(_cmd, bytes.fromhex(_hex) if _hex else b"")
                _r, _n = _wait_cmd(_cmd, 6.0)
                if _r == -1:
                    self.log("  [world-load] %d 后连接关闭" % _cmd)
                    _ok = False
                    break
            self.log("  [world-load] 完成 ok=%s（%d 步）" % (_ok, len(_steps)))
            return _ok
        except OSError as e:
            self.log("  [world-load] 失败: %s" % e)
            return False

    def run(self):
        t0 = time.time()
        tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
        for f in tpl["frames"][:8]:
            self.send(f["cmd"], bytes.fromhex(f["body_hex"]))
            time.sleep(0.03)
        time.sleep(0.3)
        if FULL_INIT:
            # MainEntry.onLogin 同款：40001 系统信息 + 1022 战斗校验
            self.send(40001, SYSTEM_INFO)
            self.send(1022, bytes.fromhex("05214688"))
            time.sleep(0.3)
        self.send(43706)
        if HANDSHAKE:
            try:
                self.log("  [handshake] 发送 1009/1011/1016 会话校验")
                self.send(1009, bytes.fromhex(
                    "000000040000000a043ab4c00dbc846b01dde0ee23c788a523502112200a487818a0"))
                time.sleep(0.05)
                self.send(1011)
                time.sleep(0.05)
                self.send(1016, (2).to_bytes(4, "big"))
                _end = time.time() + 6.0
                _got = 0
                while time.time() < _end:
                    rr = self.recv_one(0.3)
                    if rr is None:
                        continue
                    c2, b2 = rr
                    if c2 == "__closed__":
                        self.log("  [handshake] 连接被关闭")
                        break
                    self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                    self.log("  <- S2C %-6d body(%d)=%s"
                             % (c2, len(b2), b2.hex()[:64]))
                    _got += 1
                self.log("  [handshake] 收到 %d 帧" % _got)
            except OSError as e:
                self.log("  [handshake] 失败: %s" % e)
        if REPLAY_INIT:
            try:
                _seq = json.load(open(REPLAY_INIT, encoding="utf-8"))
            except Exception as e:
                _seq = []
                self.log("  [replay-init] 读取失败: %s" % e)
            def _sec(ts):
                try:
                    h, m, s2 = ts.split(":")
                    return int(h) * 3600 + int(m) * 60 + float(s2)
                except Exception:
                    return 0.0
            _sent = 0
            _fails = 0
            _prev = None
            for _it in _seq:
                _cmd = int(_it.get("cmd") or 0)
                if _cmd == 357908856:   # 登录帧（已被会话 key 解错，跳过）
                    continue
                _t = _sec(_it.get("t") or "00:00:00")
                if _prev is not None:
                    _cap = float(os.environ.get("REPLAY_CAP", "0.2") or "0.2")
                    _d = min(max(0.0, _t - _prev), _cap)
                    if _d > 0:
                        time.sleep(_d)
                _prev = _t
                try:
                    self.send(_cmd, bytes.fromhex(_it.get("body") or ""))
                    _sent += 1
                except OSError as e:
                    _fails += 1
                    self.log("  [replay-init] 发送失败 cmd=%d: %s" % (_cmd, e))
                    break
                # 边回放边收取服务器推送，避免下行缓冲堵死导致后续请求无响应
                for _ in range(6):
                    rr = self.recv_one(0.01)
                    if rr is None:
                        break
                    c2, b2 = rr
                    if c2 == "__closed__":
                        self.log("  [replay-init] 连接被服务器关闭")
                        _fails += 1
                        break
                    self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                    self._rx_count = getattr(self, "_rx_count", 0) + 1
            self.log("  [replay-init] 已回放 %d 帧，失败 %d，期间收到 %d 帧"
                     % (_sent, _fails, getattr(self, "_rx_count", 0)))
            # 回放结束后把服务器推送全部收完（静默 3 秒或最多 90 秒），再进巅峰
            _idle = 0.0
            _last = time.time()
            _got = 0
            _drain_end = time.time() + 90
            while time.time() < _drain_end and _idle < 3.0:
                rr = self.recv_one(0.3)
                if rr is None:
                    _idle = time.time() - _last
                    continue
                c2, b2 = rr
                if c2 == "__closed__":
                    self.log("  [replay-init] 静默期连接被关闭")
                    break
                _last = time.time()
                _idle = 0.0
                _got += 1
                self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
            self.log("  [replay-init] 静默期收完 %d 帧" % _got)
        if INIT_BURST > 0:
            cts = [p.get("catchTime") for p in (self.pets or []) if p.get("catchTime")]
            sent = 0
            for i in range(INIT_BURST):
                if INIT_BURST_KIND == "hb":
                    try:
                        if i % 3 == 2:
                            self.send(41228, int(time.time()).to_bytes(4,"big"))
                        else:
                            self.send(1002)
                        sent += 1
                    except OSError:
                        break
                    time.sleep(0.03)
                    continue
                k = i % 6
                try:
                    if k == 0 and cts:
                        self.send(45963, (2).to_bytes(4,"big") + (1).to_bytes(4,"big")
                                  + int(cts[i % len(cts)]).to_bytes(4,"big"))
                    elif k == 1:
                        self.send(1002)
                    elif k == 2:
                        self.send(41228, int(time.time()).to_bytes(4,"big"))
                    elif k == 3:
                        self.send(41206, (1).to_bytes(4,"big") + (0x415).to_bytes(4,"big"))
                    elif k == 4:
                        self.send(46046, bytes.fromhex("000000120001e77f000040f1000040f200000cea00000ceb"))
                    else:
                        self.send(1002)
                    sent += 1
                except OSError:
                    break
                time.sleep(0.03)
            self.log("  [init-burst] 已发 %d 帧（本号宠物 %d 只）" % (sent, len(cts)))
        if STAGED_INIT:
            try:
                _seq = json.load(open(r"C:\pktcap\full_init_seq.json", encoding="utf-8"))
            except Exception as e:
                _seq = []
                self.log("  [staged-init] 读取序列失败: %s" % e)
            _skip = {45137, 45139, 4475, 46046, 9908}
            _lite_ok = {41345, 41006, 1105, 45824, 40006, 41185, 45793, 47309,
                        2002, 2001, 2003, 40001, 1016, 41228, 43706}
            _ts_budget = 12 if STAGED_KIND == "lite" else 999
            _sent = 0
            _fails = 0
            for _it in _seq:
                _cmd = int(_it["cmd"])
                if _cmd in _skip:
                    continue
                if STAGED_KIND == "lite" and _cmd not in _lite_ok:
                    continue
                if _cmd == 41228:
                    if _ts_budget <= 0:
                        continue
                    _ts_budget -= 1
                _body = bytes.fromhex(_it.get("body") or "")
                if _cmd == 41228:
                    _body = int(time.time()).to_bytes(4, "big")
                try:
                    self.send(_cmd, _body)
                    _sent += 1
                except OSError as e:
                    _fails += 1
                    self.log("  [staged-init] 发送失败 cmd=%d: %s" % (_cmd, e))
                    break
                time.sleep(0.025)
            self.log("  [staged-init] 已发 %d 帧，失败 %d" % (_sent, _fails))
        # 真实客户端在登录后约 5s 才进巅峰（等初始化响应）；立即进巅峰可能匹配到异常状态，
        # 这里按真实节奏等待 4.2s（期间服务器会推送初始化响应，稍后一并读取）
        if not FAST_ENTRY:
            self.log("  init 发送完毕，按真实节奏等待 4.2s 再进巅峰")
            _wait_end = time.time() + float(os.environ.get("INIT_WAIT", "4.2") or "4.2")
            while time.time() < _wait_end:
                _rw = self.recv_one(0.2)
                if _rw is None:
                    continue
                _cw, _bw = _rw
                if _cw == "__closed__":
                    self.log("  ❌ socket closed (during init wait)")
                    self.ended = True
                    break
                self.events.append((round(time.time() - t0, 2), _cw, _bw.hex()))
                self.log("  <- S2C %-6d body(%d)=%s"
                         % (_cw, len(_bw), _bw.hex()[:64]))
            if FLASH_WARMUP:
                self.log("  [flash-warmup] 发面板/模式预热帧")
                _warm = [
                    (45798, bytes.fromhex(
                        "000000130000000100000002000000030000006400000005000000060000000700000008"
                        "000000090000002c0000000e000000690000003300000014000000660000001b0000001c"
                        "0000001d0000001e")),
                    (45777, b""), (45824, (0).to_bytes(4, "big")), (45773, b""),
                    (47342, b""), (47343, b""), (47309, b""),
                    (47334, b""), (47335, b""),
                ]
                for _c, _b in _warm:
                    try:
                        self.send(_c, _b)
                    except OSError:
                        break
                    time.sleep(0.1)
                _we = time.time() + 2.0
                while time.time() < _we:
                    _wr = self.recv_one(0.2)
                    if _wr is None:
                        continue
                    _wc, _wb = _wr
                    if _wc == "__closed__":
                        self.log("  ❌ socket closed (warmup)")
                        self.ended = True
                        break
                    self.events.append((round(time.time() - t0, 2), _wc, _wb.hex()))
                    self.log("  <- S2C %-6d body(%d)=%s" % (_wc, len(_wb), _wb.hex()[:64]))
            # 真实客户端进巅峰前的固定 preamble（可用 SKIP_PREAMBLE=1 关闭）
            if os.environ.get("SKIP_PREAMBLE", "0") != "1":
                self.send(46046, QUERY46046)
                time.sleep(0.1)
                self.send(47136)
                time.sleep(0.1)
                self.send(46046, QUERY46046)
                time.sleep(0.1)
        else:
            self.log("  --fast：立即进巅峰")
        # 注意：47342/47343（打开巅峰面板）在精简 init 下会被服务器断开，暂不发送
        if PEAK_FIELD_OVERRIDE:
            self.send(45137, pack_u32(1, PEAK_FIELD_OVERRIDE))
        else:
            self.send(45137, pack_u32(1, self.mode))
        self._t45137 = time.time()
        self.phase = "entering_peak"
        self.log("phase=entering_peak")
        bp_stage = 0
        last_bp_t = 0.0
        queried_opp = False
        last_46046 = 0.0
        while time.time() - t0 < self.max_seconds and not self.ended:
            if (self.phase in ("matching", "opp_query") and FIELD_SCAN
                    and not getattr(self, "battle_active", False)
                    and time.time() - getattr(self, "_fs_t", 0) > 20):
                _i = getattr(self, "_fs_i", 0)
                _f = FIELD_SCAN[_i % len(FIELD_SCAN)]
                _m = (MODE_SCAN[(_i // len(FIELD_SCAN)) % len(MODE_SCAN)]
                      if MODE_SCAN else self.mode)
                self._fs_i = _i + 1
                self._fs_t = time.time()
                self.mode = _m
                self.send(45137, pack_u32(1, _f))
                time.sleep(0.25)
                self.send(45139, pack_u32(1, _m, 0))
                self.log("  [参数扫描] 45137 field=%d + 45139 mode=%d" % (_f, _m))
            if (self.phase in ("matching", "opp_query")
                    and not self.battle_active and time.time() - getattr(self, "_ka_t", 0) > 3.0):
                if QUEUE_KA:
                    self.queue_keepalive()
                self._ka_t = time.time()
            # 周期性查询 46046（多值查询）：匹配成功后其响应里带对手 uid
            if (self.phase == "matching" and not self.battle_active
                    and not self.opp_uid and time.time() - getattr(self, "_pre_uid_t", 0) > 1.5):
                self._pre_uid_t = time.time()
                try:
                    self.send(46046, bytes.fromhex("0000000100000cec"))
                except OSError:
                    pass
            if (self.phase == "matching"
                    and not self.battle_active and time.time() - last_46046 > 1.5):
                self.send(46046, QUERY46046)
                last_46046 = time.time()
            r = self.recv_one(0.5)
            if r is not None:
                cmd, body = r
                if cmd == "__closed__":
                    self.log("❌ socket closed")
                    break
                self.events.append((round(time.time() - t0, 2), cmd, body.hex()))
                self.log("  <- S2C %-6d body(%d)=%s" % (cmd, len(body), body.hex()[:64]))
                # 对手 uid
                if cmd == 45139 and len(body) >= 4 and u32(body, 0) not in (0,):
                    self.opp_uid = u32(body, 0)
                    self.log("  opponent uid=%08X (from 45139)" % self.opp_uid)
                elif cmd == 45141 and len(body) >= 8 and u32(body, 4) != 0:
                    self.opp_uid = u32(body, 4)
                    self.log("  opponent uid=%08X (from 45141)" % self.opp_uid)
                elif (cmd == 46046 and len(body) == 8 and u32(body, 0) == 1
                      and u32(body, 4) >= 0x01000000 and not self.opp_uid):
                    self.opp_uid = u32(body, 4)
                    self.log("  opponent uid=%08X (from 46046 早期探测)" % self.opp_uid)
                # 查对手宠物
                if self.opp_uid and not queried_opp and cmd in (45139, 45141):
                    # 真实客户端顺序（45139/45141 后立刻）：40002(opp,0x1e781) → 2051 → 41635
                    try:
                        self.send(40002, self.opp_uid.to_bytes(4, "big")
                                  + bytes.fromhex("0001e781"))
                    except OSError:
                        pass
                    self.send(2051, self.opp_uid.to_bytes(4, "big"))
                    self.send(41635, self.opp_uid.to_bytes(4, "big"))
                    queried_opp = True
                    self.phase = "opp_query"
                if cmd == 46046 and len(body) >= 28:
                    try:
                        v4, v5, vuid = u32(body, 24), u32(body, 20), u32(body, 28)
                    except Exception:
                        v4 = v5 = vuid = 0
                    if v4 == 1 and v5 == 2 and vuid and vuid != self.uid:
                        if self.opp_uid != vuid:
                            self.opp_uid = vuid
                            self.log("  opponent uid=%08X (from 46046)" % vuid)
                        if not queried_opp:
                            self.send(41635, vuid.to_bytes(4, "big"))
                            queried_opp = True
                if cmd == 41635:
                    self.opp_pets = self.parse_opp_pets(body)
                    self.log("  opponent pets: %s"
                             % [("%08X/%d" % (p["catchTime"], p["level"]))
                                for p in self.opp_pets[:8]])
                    # 自动巅峰客户端在 41635 响应后立即发 BP stage1（禁对手宠）
                    if self.phase in ("matching", "opp_query") and self.opp_uid and self.bp_stage == 0:
                        bans_n = self.mode + 1
                        bans = [q["catchTime"] for q in self.opp_pets[:bans_n]]
                        if len(bans) >= bans_n:
                            self.send(45144, pad8(1, self.mode, self.opp_uid, *bans))
                            self.bp_stage = 1
                            self.last_bp_t = time.time()
                            self.phase = "bp1_sent"
                            self.log("  BP stage1 已发（禁对手 %s）" % ["%08X" % x for x in bans])
                if cmd == 45137 and self.phase == "entering_peak":
                    self.log("  进巅峰成功，等待初始化回执安静后开始匹配")
                    if WORLD_LOAD:
                        self.world_load(t0)
                    time.sleep(0.1)
                    self.send(45139, pack_u32(1, self.mode, 0))
                    self.phase = "matching"
                    self.match_start = time.time()
                    self.match_req_t = 0.0
                    self._scan_idx = 0
                    self._ka_t = 0.0
                    if QUEUE_KA:
                        self.queue_enter_burst()
                    self.log("phase=matching mode=%d" % self.mode)
                # 匹配成功 → BP
                if cmd == 45143 and self.bp_stage < 3:
                    self.log("✅ 匹配成功 mode=%d body=%s" % (self.mode, body.hex()))
                    # body = [mode][被对手禁的我方宠物…]
                    vals = [u32(body, i) for i in range(0, len(body) - 3, 4)]
                    self.banned_pets = [v for v in vals[1:] if 0x40000000 <= v <= 0x7FFFFFFF]
                    if self.banned_pets:
                        self.log("  对手禁我方宠物: %s" % ["%08X" % v for v in self.banned_pets])

                    def _poll_uid(deadline):
                        while time.time() < deadline and not self.opp_uid:
                            rr = self.recv_one(0.3)
                            if rr is None:
                                continue
                            c2, b2 = rr
                            if c2 == "__closed__":
                                return
                            self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                            self.log("  <- S2C %-6d body(%d)=%s" % (c2, len(b2), b2.hex()[:64]))
                            if c2 == 45141 and len(b2) >= 8 and u32(b2, 4):
                                self.opp_uid = u32(b2, 4)
                            elif (c2 == 46046 and len(b2) >= 32
                                  and u32(b2, 28) >= 0x01000000
                                  and u32(b2, 28) != self.uid):
                                self.opp_uid = u32(b2, 28)
                            elif c2 == 45139 and len(b2) >= 4 and u32(b2, 0):
                                self.opp_uid = u32(b2, 0)

                    def _poll_pets(deadline):
                        while time.time() < deadline and not self.opp_pets:
                            rr = self.recv_one(0.3)
                            if rr is None:
                                continue
                            c2, b2 = rr
                            if c2 == "__closed__":
                                return
                            self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                            self.log("  <- S2C %-6d body(%d)=%s" % (c2, len(b2), b2.hex()[:64]))
                            if c2 == 41635:
                                self.opp_pets = self.parse_opp_pets(b2)
                                self.log("  opponent pets: %s"
                                         % [("%08X/%d" % (p["catchTime"], p["level"]))
                                            for p in self.opp_pets[:8]])

                    # 若 45143 先到、还不知道对手 uid：主动查询 46046/等 45141（最多 25 秒）
                    if not self.opp_uid:
                        self.log("  等待对手 uid（46046/45141）…")
                        _end = time.time() + 20.0
                        _lastq = 0.0
                        while time.time() < _end and not self.opp_uid:
                            if time.time() - _lastq > 1.0:
                                self.send(46046, bytes.fromhex("0000000100000cec"))
                                _lastq = time.time()
                            rr = self.recv_one(0.3)
                            if rr is None:
                                continue
                            c2, b2 = rr
                            if c2 == "__closed__":
                                break
                            self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                            self.log("  <- S2C %-6d body(%d)=%s" % (c2, len(b2), b2.hex()[:64]))
                            if c2 == 45141 and len(b2) >= 8 and u32(b2, 4):
                                self.opp_uid = u32(b2, 4)
                            elif c2 == 45139 and len(b2) >= 4 and u32(b2, 0):
                                self.opp_uid = u32(b2, 0)
                            elif (c2 == 46046 and len(b2) == 8 and u32(b2, 0) == 1
                                  and u32(b2, 4) >= 0x01000000):
                                self.opp_uid = u32(b2, 4)
                                self.log("  opponent uid=%08X (from 46046)" % self.opp_uid)
                            elif (c2 == 46046 and len(b2) >= 32
                                  and u32(b2, 28) >= 0x01000000
                                  and u32(b2, 28) != self.uid):
                                self.opp_uid = u32(b2, 28)
                                self.log("  opponent uid=%08X (from 46046 76B)" % self.opp_uid)
                    # 查对手宠物并等待响应（服务器晚间较慢：最多等 28s，每 6s 重发一次查询）
                    if self.opp_uid and not self.opp_pets:
                        try:
                            self.send(40002, self.opp_uid.to_bytes(4, "big")
                                      + bytes.fromhex("0001e781"))
                        except OSError:
                            pass
                        for _try in range(5):
                            self.send(41635, self.opp_uid.to_bytes(4, "big"))
                            self.send(2051, self.opp_uid.to_bytes(4, "big"))
                            queried_opp = True
                            _poll_pets(time.time() + 6.0)
                            if self.opp_pets:
                                break
                            self.log("  对手宠物未回，重发 41635（%d/5）" % (_try + 1))
                    log_bans = [p["catchTime"] for p in self.opp_pets[:self.mode + 1]]
                    log_picks = [ct for ct, sk in self.battle_team[:4]] if self.battle_team else []
                    stages = self.build_bp()
                    if SEM_SEQ:
                        # 复刻 capture_sem（真实小号 3v3 对局）的完整节奏：
                        # 心跳/时间同步 → 延迟 BP → 资源加载查询 → 1016 → stage3
                        def _hb():
                            self.send(4475, bytes.fromhex("00061ae500061d0a00000002"))
                            self.send(4047)
                            self.send(41080, bytes.fromhex("00000ff6"))
                            self.send(2707, bytes.fromhex("00004e2c"))
                            self.send(9134)
                            time.sleep(0.15)
                            self.send(4475, bytes.fromhex("0016e3600016e74700000002"))
                        self.log("  [sem] 心跳/时间同步")
                        _hb()
                        time.sleep(4.6)
                        self.log("  [sem] 发 BP stage1")
                        self.send(45144, stages[0])
                        self.bp_stage = 1
                        time.sleep(2.0)
                        _hb()
                        self.send(41253)
                        self.send(42023, bytes.fromhex("00000003001e8499000f4361001e849a"))
                        self.send(41249, bytes.fromhex("0000000100000032"))
                        self.send(47342)
                        time.sleep(2.0)
                        self.log("  [sem] 发 BP stage2 + 1016")
                        self.send(45144, stages[1])
                        self.send(1016, (2).to_bytes(4, "big"))
                        time.sleep(1.2)
                        self.log("  [sem] 发 BP stage3")
                        self.send(45144, stages[2])
                    else:
                        # 严格按真实客户端节奏：每次 BP 前发 46046 匹配状态查询(0cea/0cef/0ced)，
                        # 发完阶段后等服务器 45144 回执再发下一阶段
                        def _triple():
                            for _b in ("0000000100000cea", "0000000100000cef",
                                       "0000000100000ced"):
                                try:
                                    self.send(46046, bytes.fromhex(_b))
                                except OSError:
                                    return
                                time.sleep(0.03)

                        def _wait_stage_ack(timeout=20.0):
                            _end = time.time() + timeout
                            _got = False
                            _load_cmd = 0
                            while time.time() < _end:
                                rr = self.recv_one(0.3)
                                if rr is None:
                                    continue
                                c2, b2 = rr
                                if c2 == "__closed__":
                                    return "closed", 0
                                self.events.append((round(time.time() - t0, 2), c2, b2.hex()))
                                self.log("  <- S2C %-6d body(%d)=%s"
                                         % (c2, len(b2), b2.hex()[:64]))
                                if c2 == 45144:
                                    _got = True
                                    break
                                if c2 in (2401, 2501, 2502, 2503):
                                    _load_cmd = c2
                                    break
                            return ("ack" if _got else ("load" if _load_cmd else "timeout")), _load_cmd

                        for _i in range(3):
                            _triple()
                            self.send(45144, stages[_i])
                            self.bp_stage = _i + 1
                            self.log("  [BP] stage%d 已发（%d 字节）" % (_i + 1, len(stages[_i])))
                            _res, _lcmd = _wait_stage_ack(6.0)
                            self.log("  [BP] stage%d 回执: %s" % (_i + 1, _res))
                            if _res == "closed":
                                break
                            if _res == "load":
                                self.battle_load()
                                break
                    self.bp_stage = 3
                    self.last_bp_t = time.time()
                    self.phase = "bp_done"
                    self.hb_set("(BP 完成后)")
                # 对手 ready → 我方 ready
                if cmd == 45140 and self.phase == "matching" and len(body) >= 12:
                    try:
                        m2 = int.from_bytes(body[8:12], "big")
                    except Exception:
                        m2 = 0
                    if 1 <= m2 <= 12:
                        self.log("  [45140] 有人入池 mode=%d → 立刻同模式请求" % m2)
                        for _ in range(3):
                            self.send(45139, pack_u32(1, m2, 0))
                            time.sleep(0.4)
                # 真实抓包：服务器的 2503(NOTE_READY_TO_FIGHT，开战配置) 才是加载触发点；
                # 2501 只是邀请通知，收到 2501 就开始加载会打乱服务端状态机
                if (cmd in (2401, 2502, 2503) and self.bp_stage >= 3
                        and not self.loading_started and not self.battle_active):
                    self.log("  [load] 由 cmd=%d 触发进场加载握手" % cmd)
                    self.battle_load()
                if cmd == 2441 and len(body) >= 8:
                    _b_uid, _b_mode = u32(body, 0), u32(body, 4)
                    if _b_uid == self.uid:
                        if _b_mode == 0x0A and not getattr(self, "sub_0a", False):
                            self.log("  [flash-load] 2441 0x0a 已确认 → 发 2441 0x38")
                            self.sub_0a = True
                            self.send(2441, (0x38).to_bytes(4, "big"))
                        elif _b_mode == 0x38 and not getattr(self, "ready_sent", False):
                            self.log("  [flash-load] 2441 0x38 已确认 → 发 2404")
                            self.ready_sent = True
                            time.sleep(0.05)
                            self.send(2404)
                if cmd == 2404 and not self.battle_active:
                    _b_uid = u32(body, 0) if len(body) >= 4 else 0
                    if (self.phase == "loading" and not getattr(self, "ready_sent", False)
                            and _b_uid and _b_uid != self.uid):
                        self.log("  [ready] 对手已就绪(%08X) → 2441(0x36)+2404" % _b_uid)
                        self.send(2441, (0x36).to_bytes(4, "big"))
                        time.sleep(0.08)
                        self.send(2404)
                        self.ready_sent = True
                        self.phase = "ready"
                    elif self.phase in ("bp_done", "bp1_sent", "ready"):
                        if self.phase != "ready":
                            self.send(2404)
                            self.phase = "ready"
                            self.log("  已回复 2404 ready")
                # 开战
                if cmd == 2504 and not self.battle_active:
                    self.battle_active = True
                    self.phase = "battle"
                    self.skill = self.cur_skill()
                    self.log("⚔ battle start active_pet#%d skill=%s"
                             % (self.active_idx, hex(self.skill)))
                    time.sleep(0.9)
                    self.send(2405, self.skill.to_bytes(4, "big"))
                elif cmd == 2505 and self.battle_active:
                    self.turn += 1
                    self.log("  turn %d (body starts %s)" % (self.turn, body[:4].hex()))
                    if body[:4] == self.uid.to_bytes(4, "big"):
                        time.sleep(0.15)
                        self.send(2405, self.cur_skill().to_bytes(4, "big"))
                elif cmd == 2506:
                    self.log("🏁 fight over: %s" % body.hex())
                    self.ended = True
                    break
            # 战斗卡住 → 换宠
            if (self.battle_active and not self.ended
                    and time.time() - self.last_rx > 7.0
                    and self.next_pet_idx < len(self.pets)):
                p = self.pets[self.next_pet_idx]
                self.log("⚠ 无响应 7s，换宠 #%d %08X" % (self.next_pet_idx, p["catchTime"]))
                self.send(2407, p["catchTime"].to_bytes(4, "big"))
                self.active_idx = self.next_pet_idx
                self.next_pet_idx += 1
                self.last_rx = time.time()
                time.sleep(0.3)
                self.send(2405, self.cur_skill().to_bytes(4, "big"))
            # 匹配超时
            if (self.phase == "matching" and SCAN_MODES
                    and time.time() - getattr(self, "match_req_t", 0) > 15.0):
                m = SCAN_MODES[self._scan_idx % len(SCAN_MODES)]
                self._scan_idx += 1
                if self._scan_idx % len(SCAN_MODES) == 0:
                    # 一轮模式试完 → 换 45137 的 peak 字段（可能是 6v6 场景 id）
                    if not hasattr(self, "_pf_list"):
                        self._pf_list = [11, 21, 31, 12, 13, 14, 1, 2, 3, 4, 41, 51]
                        self._pf_idx = 0
                    self._pf_idx += 1
                    pf = self._pf_list[self._pf_idx % len(self._pf_list)]
                    self.send(45137, pack_u32(1, pf))
                    self.log("  [扫描] 换 peak 字段=%d" % pf)
                    self.match_req_t = time.time()
                    continue
                self.mode = m
                self.send(45139, pack_u32(1, m, 0))
                self.match_req_t = time.time()
                self.log("  [扫描] 45139 mode=%d" % m)
            if (self.phase == "matching" and hasattr(self, "match_start")
                    and time.time() - self.match_start > 500):
                self.log("⚠ 匹配超时（250s 无匹配）")
                break
            _fast_sec = float(os.environ.get("FAST_SESSION_SEC", "12") or "12")
            if (self.phase == "entering_peak" and _fast_sec > 0
                    and time.time() - getattr(self, "_t45137", t0) > _fast_sec):
                self.log("  [快会话筛选] 45137 回执超过 12s（慢会话），放弃重登")
                self._slow_retry = True
                break
            if self.phase == "entering_peak" and time.time() - t0 > 420:
                self.log("⚠ 进巅峰超时（420s）")
                break
        try:
            self.sess.sock.close()
        except OSError:
            pass
        self.summary = {
            "retry": bool(getattr(self, "_slow_retry", False)),
            "uid": self.uid, "mode": self.mode, "key": self.key.decode() if self.key else "",
            "phase": self.phase, "turns": self.turn, "battle": self.battle_active,
            "ended": self.ended, "opp_uid": self.opp_uid,
            "my_pets": ["%08X" % p["catchTime"] for p in self.pets],
            "opp_pets": ["%08X" % p["catchTime"] for p in self.opp_pets],
            "events": self.events,
        }
        return self.summary


APPID = "20210906002"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--mode", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=150.0)
    ap.add_argument("--uid", type=int, default=919067599)
    ap.add_argument("--rt", default="7b6ba78b707d4a1191640eb130e3e933")
    ap.add_argument("--duid", default="CXMzePfDZBktReYzFxdHK13X3nSmMWiV")
    ap.add_argument("--tag", default="")
    ap.add_argument("--full-init", action="store_true")
    ap.add_argument("--fast", action="store_true", help="登录后立刻进巅峰（旧行为，可能触发匹配机器人池）")
    ap.add_argument("--server", default=None, help="优先游戏服 ip:port")
    ap.add_argument("--scan-modes", default=None, help="如 1-8：匹配阶段循环切换模式值以适配对手队列")
    ap.add_argument("--sem-seq", action="store_true", help="复刻 capture_sem 真实小号的 BP/加载节奏")
    ap.add_argument("--load-style", default="full", choices=["full", "minimal", "invite"], help="进场加载握手风格")
    ap.add_argument("--peak-field", type=int, default=0, help="45137 第二字段覆盖（0=默认）")
    ap.add_argument("--staged-init", action="store_true", help="回放官方登录序列里的账号无关基础帧")
    ap.add_argument("--staged-kind", default="full", choices=["full", "lite"], help="full=131帧基础 / lite=仅系统级帧")
    ap.add_argument("--replay-init", default="", help="回放真实客户端登录后活动序列(json)")
    ap.add_argument("--handshake", action="store_true", help="发送 1009/1011/1016 会话校验握手")
    ap.add_argument("--world-load", action="store_true", help="登录后加载世界数据（2303 宠物列表/4475/4047/42399）")
    ap.add_argument("--flash-warmup", action="store_true", help="进巅峰前发 Flash 客户端的面板/模式预热帧")
    ap.add_argument("--flash-load", action="store_true", help="进场加载用 Flash 客户端序列")
    ap.add_argument("--token-login", action="store_true", help="直接用已保存 token 登录（不 refresh）")
    ap.add_argument("--init-burst", type=int, default=0, help="登录后额外发送官方风格 init 帧数量")
    ap.add_argument("--init-burst-kind", default="mix", choices=["mix", "hb"], help="init 帧类型")
    ap.add_argument("--keepalive", action="store_true", help="发送排队保活帧（默认关闭，实测会影响匹配）")
    ap.add_argument("--field-scan", default=None, help="如 2,12,22,11,1：匹配阶段循环切换 45137 字段（每次20秒）")
    ap.add_argument("--mode-scan", default=None, help="如 1,2：配合 field-scan 交替 45139 mode")
    args = ap.parse_args()
    if not args.execute:
        print("dry: 加 --execute 才会真正联网。")
        return 0
    os.makedirs(LOG_DIR, exist_ok=True)
    fh = open(os.path.join(LOG_DIR, "battle_%s_%s.log"
                           % (time.strftime("%Y%m%d_%H%M%S"), args.tag or "mode%d" % args.mode)),
              "w", encoding="utf-8")
    # 凭证：按 uid 选择（小号用 cred_small_fresh.json），每次 refresh 后回写
    _cred_map = {
        "916411792": r"E:\seer研究室\work\cred_small_fresh.json",
        "926097051": r"E:\seer研究室\work\cred_926097051_fresh.json",
        "919067599": r"E:\seer研究室\work\cred_fresh.json",
    }
    cred_path = _cred_map.get(str(args.uid), r"E:\seer研究室\work\cred_fresh.json")
    if os.path.isfile(cred_path):
        try:
            _c = json.load(open(cred_path, encoding="utf-8"))
            if _c.get("refresh_token"):
                args.rt = _c["refresh_token"]
            if _c.get("duid"):
                args.duid = _c["duid"]
        except Exception:
            pass
    C.RT, C.DUID = args.rt, args.duid
    global FULL_INIT, FAST_ENTRY, SCAN_MODES, SEM_SEQ, LOAD_STYLE, PEAK_FIELD_OVERRIDE, FIELD_SCAN, MODE_SCAN, QUEUE_KA, INIT_BURST, INIT_BURST_KIND, STAGED_INIT, STAGED_KIND, REPLAY_INIT, HANDSHAKE, WORLD_LOAD, FLASH_WARMUP, FLASH_LOAD
    FULL_INIT = args.full_init
    FAST_ENTRY = args.fast
    SEM_SEQ = args.sem_seq
    LOAD_STYLE = args.load_style
    PEAK_FIELD_OVERRIDE = args.peak_field
    QUEUE_KA = bool(args.keepalive)
    INIT_BURST = int(args.init_burst or 0)
    INIT_BURST_KIND = args.init_burst_kind
    STAGED_INIT = bool(args.staged_init)
    STAGED_KIND = args.staged_kind
    REPLAY_INIT = args.replay_init
    HANDSHAKE = bool(args.handshake)
    WORLD_LOAD = bool(args.world_load)
    FLASH_WARMUP = bool(args.flash_warmup)
    FLASH_LOAD = bool(args.flash_load)
    if args.field_scan:
        FIELD_SCAN = [int(x) for x in args.field_scan.split(",") if x.strip()]
    if args.mode_scan:
        MODE_SCAN = [int(x) for x in args.mode_scan.split(",") if x.strip()]
    if args.scan_modes:
        a, _, b = args.scan_modes.partition('-')
        SCAN_MODES = list(range(int(a), int(b or a) + 1))
    bot = BattleBot(fh, mode=args.mode, max_seconds=args.seconds,
                    tag=("[%s] " % args.tag) if args.tag else "")
    bot.uid = args.uid
    ok = False
    _saved = {}
    if os.path.isfile(cred_path):
        try:
            _saved = json.load(open(cred_path, encoding="utf-8"))
        except Exception:
            _saved = {}
    _saved_tok = _saved.get("token") if args.token_login else None
    if _saved_tok:
        try:
            bot.log("尝试直接使用已保存 token 登录…")
            ok = bot.connect(_saved_tok, prefer=args.server)
            if ok:
                bot.uid = getattr(bot.sess, "uid", bot.uid)
        except Exception as e:
            bot.log("token 登录失败，转为 refresh: %s" % e)
            ok = False
    for attempt in ([] if ok else range(5)):
        res, err = C.refresh_token(str(args.uid), C.RT, C.DUID, APPID)
        if not res:
            bot.log("refresh failed: %s" % err)
            fh.close()
            return 2
        # 回写新的 refresh_token（防止链失效）
        try:
            if res.get("refresh_token"):
                C.RT = res["refresh_token"]
                json.dump(res, open(cred_path, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=1)
        except Exception:
            pass
        bot.log("token=%s… rt=%s…" % (res["token"][:10], (res.get("refresh_token") or "")[:8]))
        try:
            ok = bot.connect(res["token"], prefer=args.server)
            try:
                if ok and getattr(bot, "sess", None) is not None:
                    bot.uid = bot.sess.uid
            except Exception:
                pass
            break
        except Exception as e:
            bot.log("connect failed: %s" % e)
            time.sleep(1)
    if not ok:
        fh.close()
        return 1
    retries = 0
    try:
        while True:
            summary = bot.run()
            if not (isinstance(summary, dict) and summary.get("retry")):
                break
            retries += 1
            bot.log("  [fast-session] 第 %d 次重登找快会话" % retries)
            if retries > 40:
                bot.log("  [fast-session] 重试次数用完，退出")
                break
            import random as _r
            time.sleep(_r.uniform(6.0, 15.0))
            try:
                res2, err2 = C.refresh_token(str(args.uid), C.RT, C.DUID, APPID)
                if not res2:
                    bot.log("  重登刷新失败: %s" % err2)
                    break
                C.RT = res2.get("refresh_token") or C.RT
                try:
                    json.dump(res2, open(cred_path, "w", encoding="utf-8"),
                              ensure_ascii=False, indent=1)
                except Exception:
                    pass
                bot.connect(res2["token"], prefer=args.server)
            except Exception as e:
                bot.log("  重登失败: %s" % e)
                break
    finally:
        fh.close()
    out = os.path.join(LOG_DIR, "battle_summary_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    json.dump(summary, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nsaved:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

