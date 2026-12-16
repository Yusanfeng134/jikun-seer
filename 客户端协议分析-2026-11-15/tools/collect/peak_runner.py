"""自动巅峰循环：登录 → 45137 进巅峰 → BP → 出招 → 结束重排。

用法（命令行调试）：
    python peak_runner.py --seconds 120
GUI 会调用本模块的 PeakRunner。
"""

from __future__ import annotations
import paths  # noqa: E402
import config as runtime_cfg  # noqa: E402

import binascii
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from names import get_names
from battle_brain import Brain   # noqa: E402
from opp_profile import OppProfile  # noqa: E402
from telemetry import Recorder      # noqa: E402
import lineup as lineup_mod          # noqa: E402                        # noqa: E402
import os                                          # noqa: E402
from seerproto import battle, bags                 # noqa: E402
from seer_client import (C_BP, C_HEARTBEAT, C_JOIN, C_READY, C_SKILL,  # noqa: E402
                         C_SWITCH, C_TIME, S_BP, S_END, S_JOIN, S_MATCH,
                         S_READY, S_RESULT, S_START, S_TURN, SeerClient,
                         load_cfg)

# ---------------------------------------------------------------- 3v3 流程常量
MODE = 1                       # 当前模式：1=3v3, 2=6v6
MODE_3V3, MODE_6V6 = 1, 2
BASE_INTERVAL_MS = 150      # 基础出招间隔（拟人）
INTERVAL_JITTER = 0.35      # 抖动比例
LONG_PAUSE_P = 0.12         # 偶发长停顿概率
LONG_PAUSE_MS = (300, 900)  # 偶发停顿范围      # 抓包实测：45137 第二字 = 1(3v3) / 2(6v6)
C_MATCH = 45139                # 开始匹配
S_JOIN = 45137                 # 进巅峰确认
S_MATCH = 45139                # 匹配受理
S_BP = 45144                   # BP 请求
S_READY = 2404                 # ready 请求
S_START2 = 2504                # 战斗开始
S_BUF2 = 2595                  # 状态快照
S_RES2 = 2505                  # 回合结算
SKILL_ROTATION = [0x712d, 0x93b1, 0x644f, 0x644e, 0x79a7, 0x45f8, 0x7c64]

# 抓包得到的通用动作（兜底）
FALLBACK_SKILL = 0x8ff9


class PeakRunner:
    def __init__(self, log=print, mode=1, self_uids=None, cfg=None):
        self.mode = int(mode)
        self.self_uids = set(int(x) for x in (self_uids or []) if x)
        self.barrier = None          # 互配同步点（threading.Barrier）
        self.uid = int((cfg or {}).get("uid") or 0)
        self._cfg_override = cfg
        self._cfg_save_path = ""
        if cfg:
            _f = str(cfg.get("_file") or "")
            if _f.endswith(".enc"):
                _f = _f[:-4]
            elif _f.endswith(".json"):
                _f = _f[:-5]
            self._cfg_save_path = _f
            # 多号场景：即使拿不到 _file，也绝不写活动槽（否则会毁掉别的号）
            cfg["_no_global_save"] = True
        self._run_t0 = time.time()
        self._queue_t0 = 0.0
        self._panel_pre = False    # 实验已回滚（无收益）
        self._map_ack = bool(runtime_cfg.load().get("map_ack", False))
        self._use_full_init = bool(runtime_cfg.load().get("full_init", False))
        self.queue_stagger = 0.0   # 进队列前随机等待（多号错峰）
        self._inner = False          # 本局是否为内配局
        self.log = log
        self.client = None
        self.thread = None
        self.running = False
        self.stop_requested = False   # 用户点了停止：打完本局再退
        self._quick_fails = 0         # 连续快速断开次数（被顶号判断）
        self.in_battle = False
        self.pet_names = {}      # catchTime -> 精灵名
        self.my_skills = []      # 我方当前精灵可用技能
        self._last_ready = 0.0
        self._my_fainted = False
        self._last_frame_ts = 0.0
        self._drop_times = []      # 最近掉线时间戳
        _c = runtime_cfg.load()
        self._lobby_wait = int(_c.get("lobby_wait", 30))
        self._rest_every = int(_c.get("rest_every", 12))
        self._rest_minutes = int(_c.get("rest_minutes", 5))
        self._run_cfg = _c
        try:
            _pkg = (self.brain.policy.package if self.brain
                    and getattr(self.brain, "policy", None) else "")
            self.scheme = os.path.basename(str(_pkg).rstrip("\\/")) if _pkg else ""
        except Exception:                        # noqa: BLE001
            self.scheme = ""
        self._rest_every = 12      # 每 N 局休息一次
        self._rest_minutes = 5     # 休息时长（分钟）
        self._since_rest = 0
        self._max_round_seen = 0
        self._need_rematch = False
        self._pet_idx = 0
        self.opp = OppProfile(log=self.log)
        self.rec = Recorder(log=self.log)
        self.opp_uid = 0
        self.brain = None
        try:
            self.brain = Brain(log=self.log)
        except Exception:                            # noqa: BLE001
            self.brain = None
        self.last_round = None      # 最近回合状态（GUI 渲染用）
        self.state = "空闲"
        self.stats = {"matches": 0, "turns": 0, "bp": 0, "errors": 0,
                      "wins": 0, "losses": 0, "draws": 0}
        self._acc_lock = None        # 单账号进程锁（同 uid 只允许一个对战国）
        self._ka_last = 0.0          # 排队期保活：上次发帧时间
        self._ka_seq = 0             # 排队期保活：帧轮转序号
        try:
            self._queue_keepalive = bool(
                runtime_cfg.load().get("queue_keepalive", False))
        except Exception:                            # noqa: BLE001
            self._queue_keepalive = False

    # ---------------------------------------------------------------- 控制
    def start(self):
        if self.running:
            return False
        # 单账号锁：同 uid 已有进程在跑就直接拒绝，避免互相顶号（2026-11-19 事故）
        try:
            from account_lock import AccountLock
            if self.uid:
                lk = AccountLock(self.uid, log=self.log)
                ok, msg = lk.acquire()
                if not ok:
                    self.state = "账号被占用"
                    self.log("[拒绝启动] %s" % msg)
                    return False
                self._acc_lock = lk
        except Exception as e:                       # noqa: BLE001 fail-open
            self.log("[警告] 单账号锁不可用（继续运行）: %s" % e)
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def _release_acc_lock(self):
        try:
            if self._acc_lock is not None:
                self._acc_lock.release()
                self._acc_lock = None
        except Exception:                            # noqa: BLE001
            pass

    def _mark_stopped_beat(self):
        """停止后写一条"已停止"心跳，避免界面残留旧状态。"""
        try:
            import json as _json
            d = os.path.join(paths.PKTCAP, "telemetry")
            os.makedirs(d, exist_ok=True)
            uid = int(getattr(self, "uid", 0) or 0)
            f = os.path.join(d, "live_%d.json" % uid)
            _json.dump({"uid": uid, "mode": "3v3" if self.mode == 1 else "6v6",
                        "state": "已停止", "in_battle": False,
                        "queue_start": 0.0, "started": 0.0,
                        "pid": os.getpid(), "ts": time.time(), "stats": {}}, 
                       open(f, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:                            # noqa: BLE001
            pass

    def stop(self):
        """请求停止：对局中 -> 打完本局再停；不在对局 -> 立即停。"""
        if self.in_battle:
            self.stop_requested = True
            self.log("已请求停止：本局打完后停止")
            self.state = "本局结束后停止"
            return
        self.running = False
        self.stop_requested = True
        if self.client:
            self.client.close()
        self._release_acc_lock()
        self.state = "已停止"

    # ---------------------------------------------------------------- 主循环
    def _loop(self):
        cfg = self._cfg_override or load_cfg()
        if self._cfg_override and self._cfg_save_path:
            # 一次性 token 轮换后必须写回本号文件，否则下次登录必失败
            cfg["_file"] = self._cfg_save_path
        # 启动自检：提示同机残留客户端（不阻塞，只告警）
        try:
            from account_lock import LockKeeper
            LockKeeper.check_orphans(log=self.log)
        except Exception:                            # noqa: BLE001
            pass
        self._load_stats()
        last_login = 0.0
        while self.running:
            gap = time.time() - last_login
            if gap < 25:
                time.sleep(25 - gap)
            last_login = time.time()
            try:
                self.state = "登录中"
                self.client = SeerClient(cfg, log=self.log)
                ok, err = self.client.login()
                if not ok:
                    self.stats["errors"] += 1
                    self.log("登录失败: %s，10 秒后重试" % err)
                    time.sleep(10)
                    continue
                if self.stop_requested or not self.running:
                    self.log("登录后检测到停止请求，退出")
                    self.client.close()
                    return
                self.state = "已登录，等待数据推完"
                self._drain(1.5, max_wait=20)
                self.state = "已登录"
                if not self._send_init():
                    self.log("初始化失败，跳过本轮")
                    self._send_join()
                    continue

                if self._lobby_wait > 0:
                    self.log("在大厅停留 %d 秒后再进巅峰（模拟手打在线状态）"
                             % self._lobby_wait)
                    t_wait = time.time() + self._lobby_wait
                    while time.time() < t_wait and self.running:
                        time.sleep(1)
                        self._poll_control()
                        self._write_heartbeat()
                self.log("→ 已按官方序列进入匹配队列")
                self.state = "巅峰中"
                self._session_loop()
            except Exception as e:                       # noqa: BLE001
                if self.stop_requested or not self.running:
                    break
                self.stats["errors"] += 1
                self.log("会话异常: %s" % e)
                try:
                    if self.client:
                        self.client.close()
                except Exception:                        # noqa: BLE001
                    pass
                if self.running:
                    time.sleep(5)
        self._release_acc_lock()
        self.state = "已停止"

    def _drain(self, idle=1.5, max_wait=20):
        """读包直到连续 idle 秒没有新帧（消耗登录后的批量数据）。"""
        last = time.time()
        start = time.time()
        while self.running and self.client:
            try:
                items = self.client.poll(0.2)
            except Exception:                            # noqa: BLE001
                break
            if items:
                last = time.time()
                for cmd, body, chk in items:
                    # 43706/41635 也要解析：real-init 需要用本号 catchTime 构造实体查询
                    if cmd in (2504, 45137, 45141, 45144, 47341, 43706, 41635):
                        self._on_frame(cmd, body, chk)
            if time.time() - last >= idle or time.time() - start > max_wait:
                break

    def _send_init(self):
        """补发官方客户端的初始化查询序列（让服务端状态与官方一致）。

        2026-11-19 逆向结论（见 初始化序列逆向分析-2026-11-19.md）：
          官方进队前有 199–325 帧 C2S，其中 45963（实体查询）多达 361 次、
          1002 心跳 257 次、4475 批量查询 37 次。
          我们的精简版只有 18 帧 → 服务端可能判定为"空会话"，压进慢速池。

        关键修正：**实测直接照搬 182 帧完整序列会被服务端立刻断开**
          （[23:59:00] S2C 1001 → 连接断开），因为里面的实体 ID 属于别的账号。
          所以必须用**本号自己的 catchTime** 构造 45963。
        """
        mode = str(runtime_cfg.load().get("init_mode", "slim") or "slim")
        if mode == "real":
            return self._send_init_real()
        try:
            import json
            if getattr(self, "_use_full_init", False):
                _file = paths.runtime_file("full_init_seq.json")
            else:
                _file = paths.runtime_file("prejoin_seq.json")
            seqs = json.load(open(_file, encoding="utf-8"))
        except Exception as e:                           # noqa: BLE001
            self.log("初始化序列不可用: %s" % e)
            return False
        sent = 0
        for item in seqs:
            cmd = int(item["cmd"])
            body = bytes.fromhex(item["body"])
            if cmd == 41228:                 # 时间戳要用当前时间
                body = int(time.time()).to_bytes(4, "big")
            if not self.running:
                self.log("已停止，中断初始化")
                return False
            try:
                self.client.send(cmd, body)
                sent += 1
            except Exception as e:                       # noqa: BLE001
                self.log("初始化帧 %d 发送失败: %s" % (cmd, e))
                return False
            time.sleep(0.03)
        self.log("→ 已补发初始化序列 %d 帧（%s）"
                 % (sent, "完整" if getattr(self, "_use_full_init", False) else "精简"))
        try:
            self._joined = any(int(x["cmd"]) in (45137, 45139) for x in seqs)
        except Exception:                            # noqa: BLE001
            self._joined = False
        return True

    def _send_init_real(self):
        """用**本号真实 catchTime** 构造官方风格的 45963/46046/1002 序列。

        流程（对标官方进队前 199–325 帧的行为量级）：
          1. 先发少量基础帧（复用精简序列里与实体无关的部分）
          2. 用本号宠物 catchTime 批量发 45963 实体查询
          3. 每 N 条穿插 1002 心跳（官方 257 次，说明心跳密度高）
          4. 再发一批 46046 查询
        只发**只读查询**，不改任何游戏状态。
        """
        import json

        def _sleep_ms(ms):
            time.sleep(max(0.0, ms / 1000.0))

        # 1) 基础帧：取精简序列里与实体无关的（去掉 45137/45139 进队帧）
        base = []
        try:
            seqs = json.load(open(paths.runtime_file("prejoin_seq.json"),
                                 encoding="utf-8"))
            for it in seqs:
                c = int(it["cmd"])
                if c in (45137, 45139):
                    continue
                base.append((c, bytes.fromhex(it["body"])))
        except Exception:                            # noqa: BLE001
            pass
        # 精简序列里 45963 的 body 属于别的号，丢弃
        base = [(c, b) for (c, b) in base if c != 45963]

        sent = 0
        failed = 0

        def _send(cmd, body=b""):
            nonlocal sent, failed
            if not self.running:
                return False
            try:
                self.client.send(cmd, body)
                sent += 1
            except Exception as e:                   # noqa: BLE001
                failed += 1
                self.log("初始化帧 %d 发送失败: %s" % (cmd, e))
                return False
            return True

        # 2) 基础帧
        for cmd, body in base:
            if cmd == 41228:
                body = int(time.time()).to_bytes(4, "big")
            if not _send(cmd, body):
                return False
            _sleep_ms(30)

        # 3) 本号宠物 -> 45963 实体查询
        cts = list(getattr(self, "my_pets", []) or [])
        if not cts:
            try:
                cts = list(self._my_catch_times() or [])
            except Exception:                        # noqa: BLE001
                cts = []
        if not cts:
            # 主动拉一次背包（43706），用响应里的真实 catchTime
            try:
                self.log("[real-init] 主动查询背包以获取本号 catchTime…")
                self.client.send(43706)
                _got = False
                t_end = time.time() + 3.0
                while time.time() < t_end and self.running:
                    try:
                        items = self.client.poll(0.3)
                    except Exception:                # noqa: BLE001
                        break
                    for cmd, body, chk in items:
                        if cmd in (43706, 41635):
                            self._on_frame(cmd, body, chk)
                            _got = True
                    cts = list(getattr(self, "my_pets", []) or []) \
                        or list(self._my_catch_times() or [])
                    if cts:
                        break
                self.log("[real-init] 背包返回 catchTime %d 个%s"
                         % (len(cts), "" if cts else "（仍未拿到）"))
            except Exception as e:                   # noqa: BLE001
                self.log("[real-init] 查询背包失败: %s" % e)
        if not cts:
            self.log("[real-init] 没有本号 catchTime，无法构造实体查询，退回精简序列")
            return True

        # 45963 真实结构（逆向修正 2026-11-20 00:06）：
        #   [A=2][B=1][C=实体ID]  共 12 字节；A、B 恒定，C 每帧不同
        #   之前误发 8 字节（漏了 B 字段）→ 服务端判非法并断开连接
        def _f45963(entity):
            return ((2).to_bytes(4, "big") + (1).to_bytes(4, "big")
                    + int(entity).to_bytes(4, "big"))

        for i, ct in enumerate(cts, 1):
            if not _send(45963, _f45963(ct)):
                return False
            _sleep_ms(25)
            # 每 2 个实体穿插一次心跳
            if i % 2 == 0:
                _send(1002)
                _send(41228, int(time.time()).to_bytes(4, "big"))
                _sleep_ms(20)

        # 4) 反复扫多轮：官方 45963 共 361 次而 unique 实体仅 80 个，
        #    说明官方是**反复查询同一批实体**。这里按轮数逼近官方量级。
        try:
            rounds = int(runtime_cfg.load().get("init_rounds", 12) or 12)
        except Exception:                            # noqa: BLE001
            rounds = 12
        rounds = max(1, min(rounds, 40))
        for rd in range(1, rounds):
            for ct in cts:
                if not _send(45963, _f45963(ct)):
                    return False
                _sleep_ms(12)
            # 每轮结束一次心跳 + 背包查询（让服务端看到持续活动）
            _send(1002)
            _send(41228, int(time.time()).to_bytes(4, "big"))
            if rd % 3 == 0:
                _send(43706)
            _sleep_ms(30)

        # 5) 46046 查询（按本号 catchTime 区间）
        if cts:
            lo, hi = min(cts), max(cts)
            b = ((1).to_bytes(4, "big") + int(lo).to_bytes(4, "big")
                 + int(hi).to_bytes(4, "big"))
            _send(46046, b)
            _sleep_ms(30)

        self.log("→ [real-init] 已发 %d 帧（%d 个实体 x2 轮 + 心跳），失败 %d"
                 % (sent, len(cts), failed))
        self._joined = False
        return True

    def _my_catch_times(self):
        """从最近一次 43706 背包结果里拿本号 catchTime。"""
        out = []
        try:
            for _which, plist in (getattr(self, "bag_groups", {}) or {}).items():
                for ct, _pid in plist:
                    if ct:
                        out.append(int(ct))
        except Exception:                            # noqa: BLE001
            pass
        return out

    def _send_join(self):
        if getattr(self, "queue_stagger", 0):
            import random as _r
            _w = self.queue_stagger + _r.uniform(0, 8)
            self.log("进队列错峰：等待 %.0f 秒" % _w)
            time.sleep(_w)

        # 实验：模拟官方"打开巅峰面板"（UI 查询），再进队列
        if getattr(self, "_panel_pre", True):
            try:
                self.client.send(47342)
                time.sleep(0.4)
                self.client.send(47343)
                time.sleep(0.6)
                self.log("→ 已打开巅峰面板（47342/47343）")
            except Exception:                        # noqa: BLE001
                pass
        self._queue_t0 = time.time()
        """进巅峰：body = [1][mode]。互配模式下先在 barrier 处等待其他号。"""
        if self.barrier is not None:
            try:
                self.log("等待其他账号同步进队列…")
                self.barrier.wait(timeout=20)
                self.log("同步完成，一起进入队列")
            except Exception as e:                   # noqa: BLE001
                self.log("同步等待超时(%s)，单独进入队列" % type(e).__name__)
        self.client.send(C_JOIN, MODE.to_bytes(4, "big") + self.mode.to_bytes(4, "big"))
        self.log("→ 已发送进巅峰 (45137) 模式=%s"
                 % ("3v3" if self.mode == MODE_3V3 else "6v6"))
        self._bp_stage = 0
        self._last_skill = 0.0
        self._skill_idx = 0

    def _queue_keepalive_tick(self, now):
        """排队期保活：完全复刻官方在 45139 之后的帧节奏。

        官方实测（frames2，45139 之后）：
          45139 → 41635 → 46046 → 40002 → 2051 → 41206
                → 45963 x2 → 41206 → 45963 x2 → 1002 → 41228
                → 45963 x4 → 1002 → 41228 → 45963 x3 → 45144
        要点：匹配等待期间官方**持续查询自己的实体（45963）**，约每 1–2 秒一批。

        安全约束（2026-11-20 教训）：
          - 41635/2051/40002 的 body 是**对手 uid**，匹配前不知道 → 不发
          - 41206 的 body `00000001 00000415` 恒定，可安全复用
          - 45963 只用**本号** catchTime
        """
        gap = float(self._run_cfg.get("queue_keepalive_sec", 3) or 3)
        try:
            _burst = int(self._run_cfg.get("queue_ka_burst", 3) or 3)
        except Exception:                            # noqa: BLE001
            _burst = 3
        if now - getattr(self, "_ka_last", 0) < gap:
            return
        self._ka_last = now
        try:
            if self.in_battle:
                return
            cts = list(getattr(self, "my_pets", []) or [])
            # 每一"拍"发一批，模仿官方的密集查询
            idx = getattr(self, "_ka_entity_idx", 0)
            for n in range(max(1, _burst)):
                k = (getattr(self, "_ka_seq", 0) + n) % 8
                if k in (0, 1, 2, 3):
                    # 主体：实体查询（官方占比最高）
                    if cts:
                        ct = cts[(idx + n) % len(cts)]
                        self.client.send(
                            45963, (2).to_bytes(4, "big")
                            + (1).to_bytes(4, "big")
                            + int(ct).to_bytes(4, "big"))
                elif k == 4:
                    # 41206：恒定的查询帧，官方在匹配中反复发
                    self.client.send(
                        41206, (1).to_bytes(4, "big")
                        + (0x00000415).to_bytes(4, "big"))
                elif k == 5:
                    self.client.send(1002)            # 心跳
                elif k == 6:
                    self.client.send(
                        41228, int(time.time()).to_bytes(4, "big"))
                else:
                    self.client.send(43706)           # 背包（只读，顺带刷新 catchTime）
            self._ka_entity_idx = idx + max(1, _burst)
            self._ka_seq = getattr(self, "_ka_seq", 0) + max(1, _burst)
        except Exception as e:                        # noqa: BLE001
            self.log("[保活] 发送失败: %s" % e)

    def _send_match(self, force=False):
        now = time.time()
        if not force and now - getattr(self, "_last_match", 0) < 3.0:
            return
        self._last_match = now
        body = (MODE.to_bytes(4, "big") + self.mode.to_bytes(4, "big")
                + (0).to_bytes(4, "big"))
        self.client.send(C_MATCH, body)
        self.log("→ 已发送开始匹配 (45139)")

    def _queue_enter_burst(self):
        """进队瞬间：一次性发出官方的完整首屏序列（2026-11-20 逆向）。

        官方实测（frames2，45139 之后立刻连发，无间隔）：
          41635(对手uid) → 46046 → 40002(uid+1) → 2051(uid) → 41206
          → 45963 x2 → 41206 → 45963 x2 → 1002 → 41228
          → 45963 x4 → 1002 → 41228 → 45963 x3   ← 共 21 帧，然后马上 45144(BP)

        关键洞察：`41635/40002/2051` 的 body 是**对手 uid**，说明官方是在
        匹配成功瞬间发的——它整个匹配+开局链路极快，几乎没有等待窗口。

        我们能安全复刻的只有不依赖对手 uid 的部分（41206/45963/1002/41228），
        这部分先发，给服务端"这是个在正常浏览的活跃会话"的信号。
        """
        try:
            cts = list(getattr(self, "my_pets", []) or [])
            sent = 0

            def _s(cmd, body=b""):
                nonlocal sent
                self.client.send(cmd, body)
                sent += 1

            # 与官方节奏一致的连发（不加 sleep，官方也是连续发的）
            _s(41206, (1).to_bytes(4, "big") + (0x00000415).to_bytes(4, "big"))
            for i in range(min(2, len(cts))):
                _s(45963, (2).to_bytes(4, "big") + (1).to_bytes(4, "big")
                   + int(cts[i]).to_bytes(4, "big"))
            _s(41206, (1).to_bytes(4, "big") + (0x00000415).to_bytes(4, "big"))
            for i in range(2, min(4, len(cts))):
                _s(45963, (2).to_bytes(4, "big") + (1).to_bytes(4, "big")
                   + int(cts[i]).to_bytes(4, "big"))
            _s(1002)
            _s(41228, int(time.time()).to_bytes(4, "big"))
            for i in range(4, min(8, len(cts))):
                _s(45963, (2).to_bytes(4, "big") + (1).to_bytes(4, "big")
                   + int(cts[i]).to_bytes(4, "big"))
            _s(1002)
            _s(41228, int(time.time()).to_bytes(4, "big"))
            for i in range(8, min(11, len(cts))):
                _s(45963, (2).to_bytes(4, "big") + (1).to_bytes(4, "big")
                   + int(cts[i]).to_bytes(4, "big"))
            self.log("→ [enter-burst] 已连发 %d 帧（复刻官方 45139 后的首屏节奏）"
                     % sent)
        except Exception as e:                        # noqa: BLE001
            self.log("[enter-burst] 发送失败: %s" % e)

    def _session_loop(self):
        next_hb = time.time() + 5
        next_time = time.time() + 2
        idle_since = time.time()
        # 进队后立即重发一次 45139（可配）：验证"首次未被受理"假设
        try:
            _burst = int(self._run_cfg.get("match_burst", 0) or 0)
        except Exception:                                # noqa: BLE001
            _burst = 0
        _burst_left = _burst
        _burst_next = time.time() + 1.5
        while self.running and self.client and self.client.logged_in:
            if self.stop_requested and not self.in_battle:
                self.log("已请求停止且不在对局中，立即停止")
                self.running = False
                break
            try:
                items = self.client.poll(0.25)
                self._poll_control()
                self._write_heartbeat()
            except Exception as e:                       # noqa: BLE001
                if self.stop_requested or not self.running:
                    break
                self.log("连接断开: %s" % e)
                break
            for cmd, body, chk in items:
                idle_since = time.time()
                self._last_frame_ts = idle_since
                self._on_frame(cmd, body, chk)
            # 对局结束后自动重新匹配
            if self._need_rematch and not self.in_battle:
                self._need_rematch = False
                try:
                    self._bp_stage = 0
                    self._write_heartbeat("matching")
                    self.log("→ 上一局结束，重新进入匹配")
                    self._send_join()
                except Exception as e:                   # noqa: BLE001
                    self.log("重排失败: %s" % e)
                    break
            # 匹配队列保活：长时间没反应就补发 45139
            # 间隔可配（默认 60s）。2026-11-19 实测：我们的匹配耗时约等于
            # 「进队 → 首次补发」的时间，疑首次 45139 未真正入队，靠补发才生效。
            now = time.time()
            _rematch_gap = float(self._run_cfg.get("match_resend_sec", 60) or 60)
            if (getattr(self, "_last_match", 0) and not self.in_battle
                    and now - getattr(self, "_last_match", 0) > _rematch_gap
                    and not self._need_rematch):
                try:
                    self._send_match(force=True)
                except Exception:                        # noqa: BLE001
                    pass
            # 排队期保活（2026-11-20 逆向发现）：
            # 官方/重聚在 45137 之后持续发 41635/46046/40002/2051/41206/45963，
            # 我们进队后一条不发 → 服务端可能判定连接空转而断开。
            if self._queue_keepalive:
                self._queue_keepalive_tick(now)
            # 进队后立即补发若干次 45139（实验：match_burst=N）
            if (_burst_left > 0 and not self.in_battle
                    and now >= _burst_next):
                try:
                    self.client.send(
                        C_MATCH,
                        MODE.to_bytes(4, "big") + self.mode.to_bytes(4, "big")
                        + (0).to_bytes(4, "big"))
                    _burst_left -= 1
                    _burst_next = now + 2.0
                    self.log("→ [burst] 进队后补发 45139（剩 %d 次）" % _burst_left)
                except Exception:                        # noqa: BLE001
                    _burst_left = 0
            # 排队超时：长时间没匹配到 -> 断开重连，重置排队状态
            try:
                _qto = int(self._run_cfg.get("queue_timeout_sec", 420))
            except Exception:                        # noqa: BLE001
                _qto = 420
            if (not self.in_battle and self._queue_t0
                    and now - self._queue_t0 > _qto
                    and not self.stop_requested):
                self.log("排队超时（%d 秒未匹配），重连重置队列" % _qto)
                self.stats["queue_timeouts"] = self.stats.get("queue_timeouts", 0) + 1
                self._queue_t0 = time.time()
                try:
                    self.client.close()
                except Exception:                    # noqa: BLE001
                    pass
                self.client = None
                break
            if now >= next_hb:
                try:
                    self.client.send(C_HEARTBEAT)
                except Exception:                        # noqa: BLE001
                    break
                import random as _r
                next_hb = now + _r.uniform(4.2, 6.2)
            # 注意：不要发 41228 —— 实测会导致服务端直接断开连接

            # 长时间无数据：可能被顶/掉线
            if now - idle_since > 90:
                self.log("90 秒无数据，重连")
                break
            # 对局卡死：战斗中超 180 秒没结算，或回合数异常多
            if self.in_battle:
                r = getattr(self, "last_round", None) or {}
                rnd = int(r.get("round") or 0)
                if rnd > self._max_round_seen:
                    self._max_round_seen = rnd
                stuck = (time.time() - idle_since > 180) or (self._max_round_seen > 200)
                if stuck:
                    self.log("对局疑似卡死（回合=%d），强制重连重排" % self._max_round_seen)
                    self._max_round_seen = 0
                    break
        try:
            if self.client:
                self.client.close()
        except Exception:                                # noqa: BLE001
            pass
        if self.running:
            # 登录后很快被断开 -> 大概率被顶号（别处登录）或触发限流
            lived = time.time() - getattr(self, "_login_ts", 0)
            if lived < 20:
                self._quick_fails += 1
                if self._quick_fails >= 2:
                    self.log("连续快速断开：账号可能在别处登录（被顶号）或触发限流")
            else:
                self._quick_fails = 0
            now_ts = time.time()
            self._drop_times = [t for t in self._drop_times if now_ts - t < 600]
            self._drop_times.append(now_ts)
            if len(self._drop_times) >= 3:
                self.log("⚠ 10 分钟内已掉线 %d 次，冷却 5 分钟防止被处罚"
                         % len(self._drop_times))
                self._drop_times = []
                time.sleep(300)
            delay = min(60, 5 * (2 ** min(self._quick_fails, 4)))
            self.log("重排中… %d 秒后重新登录" % delay)
            time.sleep(delay)

    # ---------------------------------------------------------------- 事件
    def _on_frame(self, cmd, body, chk):
        if cmd == 2001 and getattr(self, '_map_ack', True):
            self._ack_enter_map(body)
        if os.environ.get("SANFENG_DEBUG"):
            self.log("   [S2C] cmd=%-6d len=%d" % (cmd, len(body) + 17))
        if cmd in (1001,):
            self.log("S2C 1001 登录数据 len=%d" % (len(body) + 17))
        elif cmd == 45137:
            self.log("S2C 45137 进巅峰确认")
            try:
                self._send_match()
            except Exception as e:                       # noqa: BLE001
                self.log("发匹配失败: %s" % e)
            # 进队瞬间复刻官方首屏连发（可配 enter_burst）
            try:
                if self._run_cfg.get("enter_burst"):
                    self._queue_enter_burst()
            except Exception as e:                       # noqa: BLE001
                self.log("[enter-burst] 异常: %s" % e)
        elif cmd == C_MATCH:
            self._quick_fails = 0
            self.log("S2C 45139 匹配请求已受理")
        elif cmd == S_MATCH:
            self.log("S2C 45141 匹配成功")
        elif cmd == S_BP:
            self._on_bp(body)
        elif cmd == 43706 or cmd == 41635:
            self._learn_pets(cmd, body)
        elif cmd == S_BUF2:
            pass
        elif cmd == S_START2:
            self.in_battle = True
            self._max_round_seen = 0
            self.in_battle = True
            self._inner = False
            # 只清游标与技能缓存；权威映射(petid_of/pet_names)保留
            if self.brain:
                self.brain.cursor = {}
            self.log("S2C 2504 战斗开始")
            try:
                self.rec.start_match(self.mode,
                                     self.client.uid if self.client else 0,
                                     self.opp_uid,
                                     {"stage1": getattr(self, "_bp1", None),
             "stage1_names": self._bp_names()[0],
             "stage2_names": self._bp_names()[1],
                                      "stage2": getattr(self, "_bp2", None)},
                                     inner=self._inner,
                                     scheme=(os.path.basename(
                                         getattr(getattr(self.brain, "policy", None),
                                                 "package", "") or "")))
            except Exception:                        # noqa: BLE001
                pass
        elif cmd == S_RES2:
            self._on_settle(body)
        elif cmd in (45139, 2404):
            try:
                uid = int.from_bytes(body[:4], "big") if len(body) >= 4 else 0
                if uid and uid != (self.client.uid if self.client else 0):
                    self.opp.set_opponent(uid)
                    self.opp_uid = uid
                    if uid in self.self_uids:
                        self._inner = True
                        self.log("★ 内配局：对手是自己另一个号 uid=%d" % uid)
                    if self.rec:
                        self.rec.set_opponent(uid)
            except Exception:                            # noqa: BLE001
                pass
        elif cmd == S_READY:
            now = time.time()
            if now - getattr(self, "_last_ready", 0) < 2.0:
                return
            self._last_ready = now
            self.log("S2C 2404 ready → 回复准备")
            try:
                self.client.send(C_READY)
            except Exception:                            # noqa: BLE001
                pass
        elif cmd == S_START:
            self.log("S2C 2504 战斗开始")
        elif cmd == S_TURN:
            if self.in_battle:
                self._maybe_choose_skill()
        elif cmd == 8002:
            try:
                txt = body.decode("utf-8", "ignore")
                if txt:
                    for kw in ("禁赛", "处罚", "逃跑", "封号", "违规", "警告"):
                        if kw in txt:
                            self.log("!! 系统消息含【%s】：%s" % (kw, txt[:80]))
                            break
            except Exception:                        # noqa: BLE001
                pass
        elif cmd == S_END:
            self._on_fight_over(body)

    STATS_FILE = paths.runtime_file("peak_stats.json")

    def _load_stats(self):
        try:
            import json
            if os.path.exists(self.STATS_FILE):
                d = json.load(open(self.STATS_FILE, encoding="utf-8"))
                for k in ("wins", "losses", "draws", "matches"):
                    self.stats[k] = int(d.get(k, 0))
                self.log("历史战绩：%d 胜 %d 负 %d 平"
                         % (self.stats["wins"], self.stats["losses"], self.stats["draws"]))
        except Exception:                                # noqa: BLE001
            pass

    def _save_stats(self):
        try:
            import json
            json.dump({"wins": self.stats["wins"], "losses": self.stats["losses"],
                       "draws": self.stats["draws"], "matches": self.stats["matches"],
                       "updated": time.strftime("%Y-%m-%dT%H:%M:%S")},
                      open(self.STATS_FILE, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:                                # noqa: BLE001
            pass

    def win_rate(self):
        w, l, d = self.stats["wins"], self.stats["losses"], self.stats["draws"]
        t = w + l + d
        return (w, l, d, (100.0 * w / t) if t else 0.0)

    _MAP_ACK_BODY = bytes.fromhex("00000000000007d4000001d300000194")

    def _ack_enter_map(self, body=b""):
        """回 ACK 地图进入（官方客户端行为），让服务端确认我们已在巅峰场景。

        2026-11-20 修正：`_on_frame` 传进来的 body **已经是去掉 17 字节帧头之后**的，
        旧代码又切了一次 body[17:]，导致 payload 错位 → 服务端判非法并断开。
        这就是 19:10「回 ACK 反而被断开」的真实原因，那条结论不成立。
        """
        try:
            payload = body if body else self._MAP_ACK_BODY
            # 只回 2001，2003 由服务端推送，客户端的 2003 在抓包里不存在
            self.client.send(2001, payload)
            self.log("→ 已回 ACK 进入地图（2001，%d 字节）" % len(payload))
        except Exception as e:                       # noqa: BLE001
            self.log("[map-ack] 发送失败: %s" % e)

    def _poll_control(self):
        """轮询后台下发的命令（每 2 秒）。"""
        now = time.time()
        if now - float(getattr(self, "_ctrl_ts", 0) or 0) < 2:
            return
        self._ctrl_ts = now
        try:
            import control
            d = control.peek(int(getattr(self, "_ctrl_seq", 0) or 0))
            if not d:
                return
            self._ctrl_seq = int(d.get("seq") or 0)
            action = (d.get("action") or "").strip()
            if action == "stop":
                self.log("收到后台停止指令，当前局结束后停止")
                self.stop_requested = True
            elif action == "ping":
                self.log("收到后台 ping")
        except Exception:                            # noqa: BLE001
            pass

    def _write_heartbeat(self, state="", force=False):
        """写实时状态文件，供管理后台 M6 监控（3 秒限流）。"""
        now = time.time()
        if not force and (now - float(getattr(self, "_hb_ts", 0) or 0)) < 3:
            return
        self._hb_ts = now
        try:
            import json as _json
            d = os.path.join(paths.PKTCAP, "telemetry")
            os.makedirs(d, exist_ok=True)
            info = {
                "uid": int(getattr(self, "uid", 0) or (lambda: (
                    __import__("seer_client").load_cfg() or {}).get("uid") or 0)()),
                "mode": "3v3" if self.mode == 1 else "6v6",
                "state": state or getattr(self, "state", ""),
                "in_battle": bool(getattr(self, "in_battle", False)),
                "queue_start": float(getattr(self, "_queue_t0", 0) or 0),
                "started": float(getattr(self, "_run_t0", 0) or 0),
                "pid": os.getpid(),
                "ts": time.time(),
                "stats": dict(getattr(self, "stats", {}) or {}),
            }
            tmp = os.path.join(d, "live_%d.json" % info["uid"])
            with open(tmp + ".tmp", "w", encoding="utf-8") as fh:
                _json.dump(info, fh, ensure_ascii=False)
            os.replace(tmp + ".tmp", tmp)
        except Exception:                            # noqa: BLE001
            pass

    def _human_delay(self):
        """拟人化延迟：基础间隔 ± 抖动，偶尔来一次较长停顿。"""
        import random
        c = getattr(self, "_run_cfg", None) or runtime_cfg.load()
        base = int(c.get("interval_ms", BASE_INTERVAL_MS)) / 1000.0
        jit = float(c.get("jitter", INTERVAL_JITTER))
        jitter = random.uniform(1 - jit, 1 + jit)
        delay = base * jitter
        if random.random() < float(c.get("long_pause_p", LONG_PAUSE_P)):
            delay += random.uniform(float(c.get("long_pause_min", LONG_PAUSE_MS[0])),
                                    float(c.get("long_pause_max", LONG_PAUSE_MS[1]))) / 1000.0
        if delay > 0:
            time.sleep(delay)

    def _maybe_choose_skill(self):
        """收到回合状态快照时提交本回合动作（每回合只发一次）。"""
        now = time.time()
        if now - getattr(self, "_last_skill", 0) < 0.8:
            return
        self._last_skill = now
        # 我方针亡则换人
        if getattr(self, "_my_fainted", False) and getattr(self, "my_pets", None):
            idx = getattr(self, "_pet_idx", 0)
            ct = self.my_pets[idx % len(self.my_pets)]
            self._pet_idx = idx + 1
            try:
                self.client.send(C_SWITCH, int(ct).to_bytes(4, "big"))
                self.log("  → 换人 catchTime=%d" % ct)
            except Exception as e:                       # noqa: BLE001
                self.log("换人失败: %s" % e)
            self._my_fainted = False
            return
        # 优先规则引擎
        if self.brain:
            kind, val = self.brain.decide()
            if kind == "skill" and val:
                try:
                    self.client.send(C_SKILL, int(val).to_bytes(4, "big"))
                    self.log("  → 规则出招 %s(%d)"
                             % (get_names().skill(val), val))
                    if self.brain:
                        self.brain.consume_event()
                    return
                except Exception as e:                   # noqa: BLE001
                    self.log("规则出招失败: %s" % e)
            elif kind == "item" and val:
                try:
                    inst, item = val
                    self.client.send(2406, battle.encode_item_request(inst, item))
                    self.log("  → 规则用药 item=%d" % item)
                    if self.brain:
                        self.brain.consume_event()
                    return
                except Exception as e:                   # noqa: BLE001
                    self.log("用药失败: %s" % e)
            elif kind == "switch":
                ct = self._pick_switch()
                if ct:
                    try:
                        self.client.send(C_SWITCH, int(ct).to_bytes(4, "big"))
                        self.log("  → 规则换人 catchTime=%d" % ct)
                        if self.brain:
                            self.brain.consume_event()
                        return
                    except Exception as e:               # noqa: BLE001
                        self.log("规则换人失败: %s" % e)
        idx = getattr(self, "_skill_idx", 0)
        pool = getattr(self, "my_skills", None) or SKILL_ROTATION
        sk = pool[idx % len(pool)]
        self._skill_idx = idx + 1
        try:
            self.client.send(C_SKILL, int(sk).to_bytes(4, "big"))
            self.log("  → 兜底出招 %s(%d)" % (get_names().skill(sk), sk))
        except Exception as e:                           # noqa: BLE001
            self.log("出招失败: %s" % e)

    def _on_settle(self, body):
        """结算（2505）：解码并显示对战内容，然后出下一招。"""
        my = self.client.uid if self.client else 0
        names = get_names()
        try:
            info = battle.decode_use_skill_info(body)
        except Exception as e:                           # noqa: BLE001
            self.log("S2C 2505 解码失败: %s" % e)
            info = None
        if info:
            rnd = info.get("round", 0)
            self.log("── 第 %d 回合 ──" % rnd)
            for seg in info.get("segments", []):
                who = "我方" if seg.get("userID") == my else "对手"
                sk = seg.get("skillID", 0)
                hp = seg.get("remainHp", 0)
                mx = seg.get("maxHp", 0)
                hurt = seg.get("lostHP", 0)
                crit = " 暴击" if seg.get("isCrit") else ""
                eff = seg.get("effectName") or ""
                eff = (" " + eff) if eff else ""
                pet = self._resolve_pet_name(seg.get("petcatchtime"))
                act = (names.skill(sk) if sk else "（受击/无动作）")
                self.log("  %s【%s】使用 %s%s%s  伤害%d  血量%d/%d"
                         % (who, pet, act, eff, crit, hurt, hp, mx))
                if who == "对手" and sk:
                    try:
                        self.opp.on_round(sk)
                    except Exception:                    # noqa: BLE001
                        pass
                # 额外展示技能 PP 信息
                sl = seg.get("skillList") or []
                for x in sl:
                    if x.get("skillId") == sk:
                        self.log("      %s PP=%s" % (names.skill(sk), x.get("pp")))
                        break
        self._my_fainted = False
        try:
            for seg in (info.get("segments") or []) if info else []:
                if seg.get("userID") == my and seg.get("remainHp") == 0:
                    self._my_fainted = True
                    self.log("  我方精灵阵亡")
        except Exception:                                # noqa: BLE001
            pass

        # 记录回合状态（GUI 渲染头像/血量）
        try:
            nm = get_names()
            rnd = info.get("round", 0) if info else 0
            state = {"round": rnd, "my": None, "opp": None}
            for seg in (info.get("segments") or []) if info else []:
                sl = [x.get("skillId") for x in (seg.get("skillList") or [])]
                pid = nm.pet_by_skills(sl)
                item = {"pid": pid, "name": nm.pet(pid) if pid else "?",
                        "hp": seg.get("remainHp", 0), "maxhp": seg.get("maxHp", 0),
                        "skill": nm.skill(seg.get("skillID", 0)) if seg.get("skillID") else ""}
                if seg.get("userID") == my:
                    state["my"] = item
                    if sl:
                        self.my_skills = [x for x in sl if x]
                else:
                    state["opp"] = item
            self.last_round = state
        except Exception:                                # noqa: BLE001
            pass

        if self.brain and info:
            self.brain.update(info, my)

        # 埋点：本回合明细
        try:
            if self.rec:
                mp = op = ""
                msk = osk = 0
                mhp = ohp = mmx = omx = 0
                for seg in (info.get("segments") or []) if info else []:
                    sl = [x.get("skillId") for x in (seg.get("skillList") or [])]
                    pid = get_names().pet_by_skills(sl)
                    pname = get_names().pet(pid) if pid else "?"
                    if seg.get("userID") == my:
                        mp = pname
                        msk = seg.get("skillID", 0)
                        mhp, mmx = seg.get("remainHp", 0), seg.get("maxHp", 0)
                    else:
                        op = pname
                        osk = seg.get("skillID", 0)
                        ohp, omx = seg.get("remainHp", 0), seg.get("maxHp", 0)
                self.rec.on_round(info.get("round", 0) if info else 0,
                                  mp, op, msk, osk, mhp, ohp, mmx, omx,
                                  getattr(self.brain, "event", "") if self.brain else "")
        except Exception:                            # noqa: BLE001
            pass

        # 记录我方精灵技能列表（用于下一回合选招）
        try:
            for seg in info.get("segments", []) if info else []:
                if seg.get("userID") == my:
                    sl = [x.get("skillId") for x in (seg.get("skillList") or [])
                          if x.get("skillId") and x.get("pp", 0) > 0]
                    if sl:
                        self.my_skills = sl
        except Exception:                                # noqa: BLE001
            pass

        # 出招时机在 2595（见 _maybe_choose_skill），这里只展示

    def _on_fight_over(self, body):
        """结束（2506）：显示胜负。"""
        my = self.client.uid if self.client else 0
        try:
            info = battle.decode_fight_over(body)
        except Exception as e:                           # noqa: BLE001
            self.log("S2C 2506 解码失败: %s" % e)
            return
        win = battle.fight_over_winner(info, my)
        self.in_battle = False
        self._need_rematch = True
        self.stats["matches"] += 1
        if win is True:
            self.stats["wins"] += 1
        elif win is False:
            self.stats["losses"] += 1
        else:
            self.stats["draws"] += 1
        self._save_stats()
        try:
            self.opp.finish_match()
        except Exception:                    # noqa: BLE001
            pass
        w, l = self.stats["wins"], self.stats["losses"]
        total = w + l + self.stats["draws"]
        rate = (100.0 * w / total) if total else 0.0
        self.log("══ 对局结束：%s （总第 %d 局，回合数 %s）══"
                 % ("胜利" if win else ("失败" if win is False else "未知"),
                    self.stats["matches"], info.get("roundNum")))
        self.log("   战绩：%d 胜 %d 负 %d 平  胜率 %.1f%%" % (w, l, self.stats["draws"], rate))
        # 自动休息
        try:
            self._since_rest += 1
            if self._rest_every and self._since_rest >= self._rest_every:
                self._since_rest = 0
                mins = self._rest_minutes
                self.log("⏸ 已连续 %d 局，休息 %d 分钟（降低风控风险）"
                         % (self._rest_every, mins))
                t_end = time.time() + mins * 60
                while time.time() < t_end and self.running:
                    time.sleep(5)
                self.log("▶ 休息结束，继续")
        except Exception:                            # noqa: BLE001
            pass
        try:
            if self.rec:
                res = "win" if win is True else ("lose" if win is False else "draw")
                self.rec.end_match(res, info.get("roundNum") or 0)
        except Exception:                            # noqa: BLE001
            pass
        if self.stop_requested:
            self.log("本局已结束，按请求停止")
            self.running = False
            try:
                if self.client:
                    self.client.close()
            except Exception:                            # noqa: BLE001
                pass
            self.state = "已停止"

    def _bp_strength(self):
        if getattr(self, "_bps", None) is None:
            try:
                from bp_strategy import BPStrength
                from report.script_policy import ScriptPolicy
                pol = self.brain.policy if self.brain else ScriptPolicy()
                self._bps = BPStrength(policy=pol, log=self.log)
                self.log("BP 强度模型已加载")
            except Exception as e:                       # noqa: BLE001
                self.log("BP 强度模型加载失败: %s" % e)
                self._bps = False
        return self._bps or None

    def _bp_names(self):
        """把 BP 槽位号翻译成精灵名（依赖 41635 的 catchTime→id→name 映射）。"""
        try:
            nm = get_names()
            ct_list = list(getattr(self, "opp_pets", []) or [])
            brain = getattr(self, "brain", None)

            def slot_name(slot):
                idx = int(slot) - 1
                if 0 <= idx < len(ct_list):
                    ct = ct_list[idx]
                    pid = (brain.petid_of.get(ct) if brain else None)
                    if pid:
                        return nm.pet(pid)
                return "#%s" % slot

            s1 = [slot_name(x) for x in (getattr(self, "_bp1", None) or []) if x]
            s2 = [slot_name(x) for x in (getattr(self, "_bp2", None) or []) if x]
            return s1, s2
        except Exception:                            # noqa: BLE001
            return [], []

    def _on_bp(self, body):
        self.stats["bp"] += 1
        self.log("S2C 45144 BP 请求 len=%d body=%s"
                 % (len(body) + 17, binascii.hexlify(body[:24]).decode()))
        stage = getattr(self, "_bp_stage", 0) + 1
        self._bp_stage = stage
        mine = list(getattr(self, "my_pets", None) or [])
        opp = list(getattr(self, "opp_pets", None) or [])
        slots = [0, 0, 0, 0, 0]
        bps = self._bp_strength()
        if stage == 1:
            # 禁选：对手精灵按强度降序取前 3
            if bps and opp:
                nm = get_names()
                opp_pids = [self.brain.petid_of.get(ct) if self.brain else None for ct in opp]
                pairs = [(ct, pid) for ct, pid in zip(opp, opp_pids) if pid]
                # M3：若该对手有历史阵容，优先禁其中出现的精灵
                prio_cts = set()
                try:
                    import opp_profile as _op
                    _hist = set(_op.get_lineup(int(getattr(self, "opp_uid", 0) or 0)))
                    if _hist:
                        for ct in opp:
                            pid = self.brain.petid_of.get(ct) if self.brain else None
                            if pid and nm.pet(pid) in _hist:
                                prio_cts.add(ct)
                        if prio_cts:
                            self.log("  M3 命中对手历史阵容 %d 只，优先禁选"
                                     % len(prio_cts))
                except Exception:                        # noqa: BLE001
                    pass
                ranked = bps.rank([pid for _ct, pid in pairs])
                order = {pid: i for i, (pid, _s) in enumerate(ranked)}
                _pri = [cp for cp in pairs if cp[0] in prio_cts]
                _rest = [cp for cp in pairs if cp[0] not in prio_cts]
                _pri.sort(key=lambda cp: order.get(cp[1], 99))
                _rest.sort(key=lambda cp: order.get(cp[1], 99))
                picked = (_pri + _rest)[:3]
                for i, (ct, _pid) in enumerate(picked):
                    slots[i] = ct
                    try:
                        self.log("  禁选：%s(强度 %.2f)"
                                 % (nm.pet(_pid), bps.score(_pid)))
                    except Exception:                    # noqa: BLE001
                        pass
                if not picked:
                    for i, p in enumerate(opp[:3]):
                        slots[i] = p
            else:
                for i, p in enumerate(opp[:3]):
                    slots[i] = p
        else:
            # 首发：优先用户预设（阵容预设），其次按强度
            try:
                prefs = lineup_mod.load()
                nm = get_names()
                name_of = {}
                for ct in mine:
                    pid = (self.brain.petid_of.get(ct) if self.brain else None)
                    if pid:
                        name_of[ct] = nm.pet(pid)
                names = [name_of.get(ct, "") for ct in mine]
                first_name = lineup_mod.pick_first([n for n in names if n], prefs, self.mode)
                if first_name:
                    for ct, n in name_of.items():
                        if n == first_name:
                            slots[0] = ct
                            self.log("  首发：%s（阵容预设）" % n)
                            break
                    else:
                        first_name = None
                if first_name:
                    raise SystemExit  # 已选定，跳过强度逻辑
            except SystemExit:
                pass
            except Exception:                        # noqa: BLE001
                pass
            if slots[0] == 0 and bps and mine:
                pids = [self.brain.petid_of.get(ct) if self.brain else None for ct in mine]
                pairs = [(ct, pid) for ct, pid in zip(mine, pids) if pid]
                best = bps.first_pick([pid for _ct, pid in pairs])
                ct = None
                for c, pid in pairs:
                    if pid == best:
                        ct = c
                        break
                slots[0] = ct or pairs[0][0] if pairs else (mine[0] if mine else 0)
                if best:
                    self.log("  首发：%s(强度 %.2f)" % (get_names().pet(best), bps.score(best)))
            elif mine:
                slots[0] = mine[0]
        if stage == 1:
            self._bp1 = list(slots)
        else:
            self._bp2 = list(slots)
        bp = (stage).to_bytes(4, "big") + self.mode.to_bytes(4, "big") + (0).to_bytes(4, "big")
        for v in slots:
            bp += int(v).to_bytes(4, "big")
        try:
            self.client.send(C_BP, bp)
            self.log("→ 已提交 BP 阶段%d slots=%s" % (stage, slots[:3]))
        except Exception as e:                           # noqa: BLE001
            self.log("BP 提交失败: %s" % e)

    def _learn_pets(self, cmd, body):
        """从 43706(背包) / 41635(他人) 解析 catchTime -> 精灵名。"""
        try:
            names = get_names()
            if cmd == 43706:
                info = bags.decode_backpack_response(body)
                pets = []
                for g in (info.get("groups") or []):
                    pets.extend(g.get("pets") or [])
                for p in pets:
                    ct = p.get("catchTime")
                    pid = p.get("id")
                    if ct and pid:
                        self.pet_names[int(ct)] = names.pet(pid)
                self.my_pets = [int(p["catchTime"]) for p in pets
                                if p.get("catchTime")]
                self.bag_groups = {}
                for g in (info.get("groups") or []):
                    which = g.get("which") or "?"
                    self.bag_groups[which] = [
                        (int(p.get("catchTime") or 0), int(p.get("id") or 0))
                        for p in (g.get("pets") or [])]
                if pets:
                    self.log("  已识别我方精灵 %d 只" % len(pets))
            elif cmd == 41635:
                info = bags.decode_other_pet_response(body)
                pets = info.get("pets") or []
                self.opp_pets = [int(p["catchTime"]) for p in pets if p.get("catchTime")]
                nm = get_names()
                for p in pets:
                    ct, pid = p.get("catchTime"), p.get("id")
                    if ct and pid:
                        self.pet_names[int(ct)] = nm.pet(pid)
                        if self.brain:
                            self.brain.petid_of[int(ct)] = int(pid)
                if self.opp_pets:
                    self.log("  已识别对手精灵 %d 只（权威映射）" % len(self.opp_pets))
                try:
                    _uid = int(getattr(self, "opp_uid", 0) or 0)
                    if _uid and self.opp_pets:
                        _nm = get_names()
                        _names = []
                        for _ct in self.opp_pets:
                            _pid = self.brain.petid_of.get(_ct) if self.brain else None
                            if _pid:
                                _names.append(_nm.pet(_pid))
                        if _names:
                            import opp_profile as _op
                            _op.save_lineup(_uid, _names)
                            self.log("  已记住对手阵容 %d 只（M3）" % len(_names))
                except Exception:                        # noqa: BLE001
                    pass
                for p in (info.get("pets") or []):
                    ct = p.get("catchTime")
                    pid = p.get("id")
                    if ct and pid:
                        self.pet_names[int(ct)] = names.pet(pid)
        except Exception as e:                           # noqa: BLE001
            self.log("精灵名解析失败 cmd=%d: %s" % (cmd, e))

    def _resolve_pet_name(self, catchtime):
        """catchTime -> 精灵名（brain 反查优先）。"""
        ct = int(catchtime or 0)
        if not ct:
            return "?"
        try:
            brain = getattr(self, "brain", None)
            if brain:
                pid = brain.petid_of.get(ct)
                if pid:
                    return get_names().pet(pid)
        except Exception:                            # noqa: BLE001
            pass
        name = self.pet_names.get(ct)
        if name:
            return name
        # 放宽：用已知技能列表按"重叠最多"兜底识别
        try:
            brain = getattr(self, "brain", None)
            skills = (getattr(brain, "skills_of", {}) or {}).get(ct) if brain else None
            if skills:
                nm = get_names()
                pid = nm.pet_by_skills_exact(skills)
                if pid:
                    return nm.pet(pid)
        except Exception:                            # noqa: BLE001
            pass
        return "精灵%#x" % ct

    def _pet_label(self, catchtime):
        return self.pet_names.get(int(catchtime or 0), "精灵%#x" % int(catchtime or 0))

    def _my_pets(self):
        """我方精灵 catchTime 列表（登录数据里解析，失败则返回空）。"""
        try:
            pass
            info = getattr(self, "_pet_cache", None)
            if info:
                return info
        except Exception:                                # noqa: BLE001
            pass
        return getattr(self, "_pet_cache", [])

    def _on_turn(self, body):
        self.stats["turns"] += 1
        skill = FALLBACK_SKILL
        try:
            from report.script_policy import ScriptPolicy   # type: ignore
            if not hasattr(self, "_policy"):
                self._policy = ScriptPolicy()
        except Exception:                                # noqa: BLE001
            self._policy = None
        try:
            self.client.send(C_SKILL, int(skill).to_bytes(4, "big"))
        except Exception as e:                           # noqa: BLE001
            self.log("出招失败: %s" % e)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--mode", type=int, default=2, choices=(1, 2),
                    help="1=3v3, 2=6v6")
    args = ap.parse_args(argv)
    r = PeakRunner(log=lambda m: print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True),
                    mode=args.mode)
    r.start()
    try:
        time.sleep(args.seconds)
    finally:
        r.stop()
    print("统计:", r.stats, "状态:", r.state)


if __name__ == "__main__":
    main()


def _reload_rules_impl(self, package=""):
    """热重载规则引擎（不断线、不中断对局）。"""
    try:
        import importlib
        import battle_brain
        import names as names_mod
        try:
            from report import script_policy as sp
            importlib.reload(sp)
        except Exception:                                # noqa: BLE001
            pass
        importlib.reload(names_mod)
        importlib.reload(battle_brain)
        self.brain = battle_brain.Brain(log=self.log, package=package)
        self.log("规则已热重载（未中断对战）")
        return True
    except Exception as e:                               # noqa: BLE001
        self.log("热重载失败: %s" % e)
        return False


PeakRunner.reload_rules = _reload_rules_impl


def _pick_switch_impl(self):
    """挑一个还活着的精灵换上去（优先脚本切换优先级）。"""
    try:
        cands = [ct for ct in (getattr(self, "my_pets", None) or [])
                 if ct != getattr(getattr(self, "brain", None), "cur_my", 0)]
        try:
            prefs = lineup_mod.load()
            nm = get_names()
            brain = getattr(self, "brain", None)
            def _name(ct):
                pid = brain.petid_of.get(ct) if brain else None
                return nm.pet(pid) if pid else ""
            ordered = lineup_mod.rank([_name(c) or ("#%d" % c) for c in cands],
                                      prefs, self.mode)
            by_name = {}
            for c in cands:
                by_name.setdefault(_name(c) or ("#%d" % c), c)
            cands = [by_name[n] for n in ordered if n in by_name]
        except Exception:                            # noqa: BLE001
            pass
        if not cands:
            return None
        brain = getattr(self, "brain", None)
        if brain and getattr(brain, "policy", None):
            for pid in (getattr(brain.policy, "switch_default", None) or []):
                for ct in cands:
                    if brain.petid_of.get(ct) == pid:
                        return ct
        return cands[0]
    except Exception:                                # noqa: BLE001
        return None


PeakRunner._pick_switch = _pick_switch_impl
