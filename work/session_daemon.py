# -*- coding: utf-8 -*-
"""常驻会话进程：GUI 通过 stdin/stdout 发送命令/接收事件。

命令（每行一个 JSON）:
  {"cmd":"login","uid":918384667,"mode":1,"field":1}
  {"cmd":"start","rounds":0}        # 0=持续连打
  {"cmd":"stop"}
  {"cmd":"logout"}
  {"cmd":"quit"}

事件（每行以 @@EVT@@ 开头 + JSON）:
  {"type":"status","state":"offline|logging|online|running|error", ...}
  {"type":"log","line":"..."}
  {"type":"roster","pets":[[ct,sp],...]}
"""
import json
import os
import queue
import sys
import threading
import time
import traceback

import client_paths as _CP
import log_uploader

WORK = _CP.WORK
sys.path.insert(0, WORK)

import flash_bot as FB  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

STATS_FILE = os.path.join(WORK, "match_stats.jsonl")
DEFAULT_DAILY = int(os.environ.get("DAILY_MAX_MATCHES", "40"))


LOG_DIR = os.path.join(WORK, "logs")
LOG_UID = 0        # 当前登录账号（日志前缀用）


def _log_path(kind="session"):
    return os.path.join(LOG_DIR, "%s_%s.log" % (kind, time.strftime("%Y-%m-%d")))


def _file_log(text):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(_log_path("session"), "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass


def _clean_old_logs(days=14):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        cutoff = time.time() - days * 86400
        for fn in os.listdir(LOG_DIR):
            fp = os.path.join(LOG_DIR, fn)
            try:
                if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
                    os.remove(fp)
            except OSError:
                continue
    except OSError:
        pass


def emit(obj):
    try:
        sys.stdout.write("@@EVT@@" + json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001
        pass


_ts = lambda: time.strftime("%H:%M:%S")


def _log(msg):
    try:
        msg = __import__('client_paths').mask_sensitive(msg)
    except Exception:  # noqa: BLE001
        pass
    _pfx = ("[U%d] " % LOG_UID) if LOG_UID else ""
    line = "[%s] %s%s" % (_ts(), _pfx, msg)
    _file_log(line)
    emit({"type": "log", "line": line})


FB.log = _log


def _enter_cooldown_minutes(streak, base=30, cap=120):
    """v1.9.11: repeated 45137 fails escalate the local cooldown."""
    try:
        n = max(1, int(streak))
    except (TypeError, ValueError):
        n = 1
    try:
        b = max(1, int(base))
    except (TypeError, ValueError):
        b = 30
    try:
        c = max(b, int(cap))
    except (TypeError, ValueError):
        c = 120
    return max(1, min(c, b * n))


def _is_proper_surrender(reason):
    """v1.9.13: 2506 reason=8 is a proper surrender; reason=1 is a mid-match exit."""
    try:
        return int(reason) == 8
    except (TypeError, ValueError):
        return False


def _should_stop_after_battle(stopped, er0, res_reason):
    """v1.9.16: proper surrender (reason=8) continues even for no_skill_available."""
    if _is_proper_surrender(res_reason):
        return False
    return bool(stopped or er0 == "no_skill_available")


def _match_fail_limit(mode):
    """v1.9.18: 6v6 silent timeout usually means throttle/empty queue; retry once, not 4x."""
    return 1 if int(mode or 0) == 2 else 4


def _six_v_six_min_gap():
    try:
        return max(0.0, float(os.environ.get("FLASH_6V6_MIN_GAP", "90")))
    except (TypeError, ValueError):
        return 90.0


def _inter_game_pace(mode, pace):
    """v1.9.18: enforce a 6v6 pacing floor to avoid server match throttling."""
    try:
        p = float(pace)
    except (TypeError, ValueError):
        p = 12.0
    if int(mode or 0) == 2:
        p = max(p, _six_v_six_min_gap())
    return p


class Daemon:
    def __init__(self):
        self.bot = None
        self.uid = 0
        self.mode = 1
        self.field = 1
        self.state = "offline"
        self.server = ""
        self.pets = 0
        self.stop_event = threading.Event()
        self.pending_logout = False
        self.quit = False
        self.cmd_q = queue.Queue()
        self.keepalive_stop = threading.Event()
        self.keepalive_thread = None
        self.limiter = FB.PeakRateLimiter()
        self._rate_max = FB.MAX_PER_HOUR
        self._rate_gap = FB.MIN_GAP
        self._enter_block_until = 0.0       # v1.9.11 45137 后进程内短锁（防连点）
        self._enter_reject_streak = 0       # v1.9.11 连续 45137 次数（升级冷却）

    # ---------------- 状态 ----------------
    def status(self, state=None, msg="", **extra):
        try:
            import client_paths as _cp
            _srv = _cp.mask_sensitive(getattr(self, "server", ""))
        except Exception:  # noqa: BLE001
            _srv = getattr(self, "server", "")
        try:
            _file_log("[%s] [STATUS] %s uid=%s pets=%s server=%s msg=%s"
                      % (_ts(), state, getattr(self, "uid", 0),
                         getattr(self, "pets", 0), _srv, msg))
        except Exception:  # noqa: BLE001
            pass
        if state:
            self.state = state
        ev = {"type": "status", "state": self.state, "uid": self.uid,
              "server": _srv, "pets": self.pets, "msg": msg}
        ev.update(extra)
        emit(ev)

    # ---------------- 保活 ----------------
    def _keepalive(self):
        while not self.keepalive_stop.is_set():
            if self.state != "online" or self.bot is None or self.bot.sess is None:
                time.sleep(0.5)
                continue
            try:
                self.bot.send(1002)
                frames, closed = self.bot.read_frames(0.6)
                if closed:
                    _log("⚠ 保活检测到连接断开")
                    self._close_bot()
                    self.status("offline", "连接断开")
            except Exception:  # noqa: BLE001
                time.sleep(1.0)

    def _start_keepalive(self):
        self._stop_keepalive()
        self.keepalive_stop = threading.Event()
        self.keepalive_thread = threading.Thread(target=self._keepalive, daemon=True)
        self.keepalive_thread.start()

    def _stop_keepalive(self):
        try:
            self.keepalive_stop.set()
        except Exception:  # noqa: BLE001
            pass
        self.keepalive_thread = None

    # ---------------- 连接管理 ----------------
    def _close_bot(self):
        bot = self.bot
        self.bot = None
        self.state = "offline"
        self.server = ""
        self.pets = 0
        if bot is not None and bot.sess is not None:
            try:
                bot.sess.sock.shutdown(2)
            except Exception:  # noqa: BLE001
                pass
            try:
                bot.sess.sock.close()
            except Exception:  # noqa: BLE001
                pass

    def cmd_login(self, cmd):
        if self.state in ("online", "running"):
            _log("已经登录（uid=%d）" % self.uid)
            return
        uid = int(cmd.get("uid") or 0)
        if not uid:
            self.status("error", "缺少 uid")
            return
        self.uid = uid
        global LOG_UID
        LOG_UID = uid
        try:
            _off = CP.official_running() if hasattr(CP, "official_running") else []
            if _off:
                _log("⚠ 检测到官方客户端在线（%s）：同账号登录会互相顶号，"
                     "建议先关闭官方客户端再开始" % ",".join(_off))
        except Exception:                      # noqa: BLE001
            pass
        self.mode = int(cmd.get("mode") or 1)
        self.field = int(cmd.get("field") or 1)
        try:
            os.environ["PEAK_ENTER_FIELD"] = str(self.field)
        except Exception:                      # noqa: BLE001
            pass
        self.status("logging", "正在登录 %d …" % uid)
        bot = FB.FlashBot(uid, self.mode, self.field)
        t0 = time.time()
        try:
            bot.connect()
        except FB.AccountBusyError as e:
            self.bot = None
            _log("登录失败：账号可能在其他客户端在线（顶号）: %r" % (str(e)[:80],))
            self.status("error", "账号被占用/顶号")
            return
        except Exception as e:  # noqa: BLE001
            self.bot = None
            _log("登录异常: %r" % (str(e)[:120],))
            self.status("error", "登录失败")
            return
        self.bot = bot
        self.pets = len(bot.pets)
        us = getattr(bot, "used_server", None)
        self.server = ("%s:%d" % us) if us else ""
        _log("登录成功：uid=%d 服务器=%s 宠物=%d 用时 %.2fs"
             % (uid, self.server or "?", self.pets, time.time() - t0))
        roster = []
        for p in (bot.pets or []):
            ct = int(p.get("catchTime") or 0)
            sp = int(p.get("id") or 0)
            if ct and sp:
                roster.append([ct, sp])
        emit({"type": "roster", "uid": uid, "pets": roster})
        self.status("online", "已登录", enter_s=None)
        self._start_keepalive()

    def cmd_logout(self):
        _log("退出登录…")
        self._stop_keepalive()
        try:
            log_uploader.try_upload(self.uid, {"reason": "logout"})
        except Exception:              # noqa: BLE001
            pass
        self._close_bot()
        self.status("offline", "已退出")

    # ---------------- 对局 ----------------
    def _daily_count(self):
        today = time.strftime("%Y-%m-%d")
        n = 0
        try:
            with open(STATS_FILE, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except Exception:  # noqa: BLE001
                        continue
                    if (str(r.get("uid")) == str(self.uid)
                            and str(r.get("ts", "")).startswith(today)):
                        n += 1
        except OSError:
            pass
        return n

    def _after_anomaly(self, uid, stopped, reason):
        """Return a stop caption when two consecutive protections apply to this account."""
        if not stopped or getattr(self, "_anomaly_uid", None) != uid:
            self._anomaly_streak = 0
            self._anomaly_uid = uid
        if not stopped:
            return ""
        if reason == "action_unconfirmed":
            self._anomaly_streak = 0
            _log("收到出招回执但未确认结算，停止本轮，不累计为连续异常")
            return "动作结果未确认，已停止，请检查对局状态"
        reason_text = {
            "no_skill_available": "无可用技能或替补",
            "switch_unconfirmed": "换宠未确认且无可用目标",
            "anomaly_zero_action": "连续零动作",
            "anomaly_long_stall": "长局无进展",
            "anomaly_zero_damage": "连续零伤害",
            "anomaly_hp_unknown": "血量未知且连续零动作",
            "battle_stall": "等待结算超时",
            "anomaly_near_timeout": "接近单局时限",
        }.get(reason, "异常对局")
        self._anomaly_streak += 1
        _log("⚠ 本局异常自检主动收尾（%s）→ 不计入正常对局" % reason_text)
        if self._anomaly_streak < 2:
            return ""
        try:
            import risk_guard
            minutes = risk_guard.note_soft(uid, "异常对局连续收尾", 20)
        except Exception:
            minutes = 0
        caption = ("冷却 %d 分钟" % minutes if minutes else "冷却记录失败，请暂停并检查本地存储")
        msg = "连续 %d 局异常收尾，%s" % (self._anomaly_streak, caption)
        _log("⚠ %s" % msg)
        return msg

    def _note_enter_restricted(self):
        """v1.9.11: record escalated cooldown and lock rapid retries."""
        self._enter_reject_streak = min(9, int(getattr(self, "_enter_reject_streak", 0) or 0) + 1)
        _mins = _enter_cooldown_minutes(self._enter_reject_streak)
        self._enter_block_until = time.time() + 120.0
        try:
            import risk_guard as _RG1
            _got = _RG1.note_soft(self.uid, "服务器暂时拒绝进入巅峰（45137）", _mins)
            _log("⚠ 已记录短冷却 %d 分钟（第 %d 次 45137；"
                 "120 秒内禁止再次开始；可换客户端验证，确认正常后"
                 "在工具页「解除冷却」）" % (_got, self._enter_reject_streak))
            return _got
        except Exception as _e:        # noqa: BLE001
            _log("⚠ 45137 冷却写入失败（%r）；进程内先锁定 120 秒" % (str(_e)[:80],))
            return _mins

    def cmd_start(self, cmd):
        _stop_caption = ""
        # 每次开始按 GUI 当前选择同步模式（3v3/6v6）
        try:
            _nm = int(cmd.get("mode") or self.mode or 1)
            _nf = int(cmd.get("field") or self.field or 1)
            if _nm != self.mode or _nf != self.field:
                _log("切换模式：%s（进场 field=%d）"
                     % ("6v6" if _nm == 2 else "3v3", _nf))
            self.mode = _nm
            self.field = _nf
            os.environ["PEAK_ENTER_FIELD"] = str(self.field)
            if self.bot is not None:
                self.bot.mode = self.mode
                self.bot.field = self.field
        except (TypeError, ValueError):
            pass
        try:
            import risk_guard as _RG0
            _blk = _RG0.check(self.uid)
            if _blk:
                _log("⚠ 该账号处于风控保护冷却：%s（%s 自动解除）→ 暂不开始；"
                     "确认账号正常可在工具页「解除冷却」"
                     % (_blk[1], _RG0.fmt(_blk[0])))
                self.status("online", "账号冷却中，%s 解除"
                            % _RG0.fmt(_blk[0]))
                return
        except Exception as _e:            # noqa: BLE001
            _log("⚠ 读取本地冷却失败（%r），仅使用进程内保护" % (str(_e)[:80],))
        try:
            _until = float(getattr(self, "_enter_block_until", 0) or 0)
            if time.time() < _until:
                _left = max(1, int(_until - time.time() + 0.999))
                _log("⚠ 45137 失败后的防连点保护中：%d 秒内不开始，请等待冷却自动解除"
                     % _left)
                self.status("online", "防连点保护中，%d 秒后可开始" % _left)
                return
        except (TypeError, ValueError):
            pass
        if self.bot is None or self.state not in ("online",):
            _log("请先登录再开始")
            self.status("online", "请先登录")
            return
        try:
            self._rate_max = int(cmd.get("max_per_hour") or self._rate_max)
            self._rate_gap = float(cmd.get("min_gap") or self._rate_gap)
        except (TypeError, ValueError):
            pass
        self.limiter = FB.PeakRateLimiter(max_per_hour=self._rate_max,
                                         min_gap=self._rate_gap)
        rounds = int(cmd.get("rounds") or 0)
        continuous = rounds <= 0
        rounds = 1000000 if continuous else rounds
        daily_max = int(cmd.get("daily_max") or DEFAULT_DAILY)
        done = self._daily_count()
        if daily_max > 0 and done >= daily_max:
            _log("[防封] 今日已打 %d 局（上限 %d），不开始" % (done, daily_max))
            self.status("online", "今日上限已到")
            return
        ok, why = self.limiter.check()
        while (not ok and not self.stop_event.is_set()
               and not self.pending_logout):
            try:
                _wait_s = min(max(int(self.limiter.wait_seconds()), 5), 300)
            except Exception:                      # noqa: BLE001
                _wait_s = 60
            _log("[频率限制] 暂不进巅峰：%s，等待 %d 秒后继续" % (why, _wait_s))
            self.status("online", "等待频率限制…")
            _t_end = time.time() + _wait_s
            while (time.time() < _t_end
                   and not self.stop_event.is_set()
                   and not self.pending_logout):
                time.sleep(0.5)
            ok, why = self.limiter.check()
        if not ok:
            _log("[频率限制] 暂不进巅峰：%s" % why)
            self.status("online", "频率限制")
            return
        # Check the actual roster before filtering. Do not mutate the primary bag.
        bot = self.bot
        _issue = FB._lineup_issue(getattr(bot, "pets", None), self.mode)
        if _issue:
            self._rtd("lineup_blocked", uid=self.uid, mode=self.mode, before_enter=True)
            _log("⚠ %s，未发送进场请求" % _issue)
            self.status("online", _issue)
            return
        self._abnormal_streak = 0
        self._abnormal_total = 0
        self.stop_event.clear()
        self.status("running", "正在进入巅峰…")
        self._rtd("session_open", uid=int(self.uid or 0),
                  mode=int(self.mode or 1),
                  version=str(getattr(_CP, "VERSION", "?")))
        _log("模式：%s（%s）"
             % ("持续连打" if continuous else "%d 局" % rounds,
                "6v6" if self.mode == 2 else "3v3"))
        in_battle = False
        queued = False
        try:
            _sock = getattr(getattr(bot, "sess", None), "sock", None)
            try:
                _dead = (_sock is None) or (_sock.fileno() < 0)
            except Exception:                  # noqa: BLE001
                _dead = True
            if _dead:
                _log("会话连接已断开，请重新登录后再开始")
                self.status("offline", "连接已断开")
                return
            if not bot.enter_peak_session():
                _code = getattr(bot, "enter_fail_reason", "") or "unknown"
                _msg = getattr(bot, "enter_fail_msg", "") or "进巅峰失败"
                _log("未能进入巅峰：%s" % _msg)
                self._rtd("enter_peak_blocked", uid=int(self.uid or 0),
                          mode=int(self.mode or 1), code=str(_code),
                          reason=str(_msg)[:200])
                self._upload_async("enter_failed:" + str(_code))
                if _code == "restricted":
                    self._note_enter_restricted()
                _stop_caption = _msg
                self.status("online", _msg)
                if _code in ("restricted", "official_client", "lineup",
                             "time_window"):
                    _log("[防封] 已自动停止本次连打（原因：%s），"
                         "请按提示处理后重新开始" % _code)
                return
            self._enter_reject_streak = 0
            self._enter_block_until = 0.0
            self.limiter.record()
            _log("[频率限制] 已记录本次进巅峰（近 1 小时 %d/%d 次）"
                 % (len(self.limiter.entries), FB.MAX_PER_HOUR))
            for rnd in range(rounds):
                if self.stop_event.is_set() or self.pending_logout:
                    _log("收到停止请求（当前局已完成），退出连打")
                    break
                q = self._daily_count()
                if daily_max > 0 and q >= daily_max:
                    _log("[防封] 今日已打 %d 局（上限 %d），停止" % (q, daily_max))
                    break
                bot.end_reason = "unknown"
                bot.stat_match = None
                bot.stat_rounds = 0
                bot.stat_won = None
                bot.stat_battle_sec = None
                if rnd:
                    bot.stat_enter = None
                # 防封：连续 2 次异常对局 → 自动冷却 60 分钟（重聚同款策略）
                if getattr(self, "_abnormal_streak", 0) >= 2:
                    _log("[防封] 连续 %d 次异常对局，自动冷却 60 分钟…"
                         % self._abnormal_streak)
                    self.status("online", "连续异常，冷却 60 分钟")
                    _cd = time.time() + 3600
                    while (time.time() < _cd and not self.stop_event.is_set()
                           and not self.pending_logout):
                        time.sleep(1.0)
                    self._abnormal_streak = 0
                    if self.stop_event.is_set() or self.pending_logout:
                        break
                    self.status("running", "冷却结束，继续")
                # 每局开始前会话健康检查（断线则自动重登）
                if rnd:
                    if not self._sess_alive():
                        _log("检测到会话已断开 → 自动重连")
                        if not self._relogin():
                            _log("重连失败，停止连打")
                            break
                        bot = self.bot
                    ok2, why2 = self.limiter.check()
                    while (not ok2 and not self.stop_event.is_set()
                           and not self.pending_logout):
                        try:
                            _wait_s = min(max(int(self.limiter.wait_seconds()), 5), 300)
                        except Exception:              # noqa: BLE001
                            _wait_s = 60
                        _log("[频率限制] %s，等待 %d 秒后继续" % (why2, _wait_s))
                        self.status("running", "等待频率限制…")
                        _t_end = time.time() + _wait_s
                        while (time.time() < _t_end
                               and not self.stop_event.is_set()
                               and not self.pending_logout):
                            time.sleep(0.5)
                        ok2, why2 = self.limiter.check()
                    if not ok2:
                        _log("[频率限制] 停止连打：%s" % why2)
                        break
                    self.limiter.record()
                mode = self.mode
                bot._match_rejected = False
                try:
                    # Only round zero already entered. A replacement session must
                    # follow the same single-entry path as any other later round.
                    m = bot.match() if rnd == 0 else bot.requeue()
                except (ConnectionError, ConnectionAbortedError, ConnectionResetError,
                        BrokenPipeError, OSError, RuntimeError) as _me:
                    _log("连接已断开（%s）→ 尝试自动重连" % str(_me)[:80])
                    try:
                        bot.safe_abort(queued=False, reason="disconnect")
                    except Exception:              # noqa: BLE001
                        pass
                    _retry_env = int(__import__("os").environ.get("FLASH_RELOGIN_RETRY", "3"))
                    _ok_rl = False
                    for _try in range(max(1, _retry_env)):
                        time.sleep(5)
                        if self._relogin():
                            _ok_rl = True
                            break
                    if _ok_rl and rnd + 1 < rounds:
                        _log("已自动重连，继续下一局")
                        bot = self.bot
                        continue
                    self.status("offline", "连接已断开，请重新登录")
                    return
                if getattr(bot, "_match_rejected", False):
                    import risk_guard
                    mins = risk_guard.note_soft(self.uid, "服务器拒绝匹配（45139）", 30)
                    _log("45139 已停止匹配，冷却 %d 分钟" % mins if mins
                         else "45139 已停止匹配，冷却写入失败")
                    _context = getattr(bot, "match_refusal_context", "") or "unconfirmed"
                    _hint = ("请核对模式和开放时段" if _context == "outside_typical_window"
                             else "原因未确认")
                    self._rtd("match_rejected", uid=int(self.uid or 0), mode=int(self.mode or 1),
                              context=str(_context), entry_confirmed=True)
                    self._upload_async("match_rejected")
                    _stop_caption = ("匹配被拒（45139），%s，%s" %
                                     (_hint, "冷却 %d 分钟" % mins if mins else "已停止"))
                    self.status("online", _stop_caption)
                    bot.safe_abort(queued=False, reason="match_rejected")
                    break
                if not m:
                    if self.stop_event.is_set():
                        bot.safe_abort(queued=True, reason="user_stop")
                        break
                    _log("第 %d 局匹配失败" % (rnd + 1))
                    _er = getattr(bot, "enter_fail_reason", "")
                    if _er in ("restricted", "official_client", "lineup",
                               "time_window", "missing_entry", "heal"):
                        _stop_caption = getattr(bot, "enter_fail_msg", "") or "进场未确认，已停止"
                        self._rtd("enter_peak_blocked", uid=self.uid, mode=self.mode, code=_er,
                                  reason=_stop_caption[:200])
                        self._upload_async("enter_failed:" + str(_er))
                        _log("[防封] 匹配失败原因：%s → 停止连打（不重试）"
                             % getattr(bot, "enter_fail_msg", _er))
                        if _er == "restricted":
                            self._note_enter_restricted()
                        try:
                            bot.safe_abort(queued=False, reason="match_blocked")
                        except Exception:      # noqa: BLE001
                            pass
                        break
                    if rnd > 0 and getattr(bot, "requeue_failed", False):
                        _log("45137 无有效回执，停止本轮，不自动重登或重发")
                        _stop_caption = "重新进入巅峰失败，已停止"
                        self.status("online", _stop_caption)
                        break
                    # v1.3.14：6v6 白天（周间 20:00 前）通常不开放，别无限重试
                    try:
                        _md = int(getattr(bot, "mode", 1) or 1)
                        _lt = time.localtime()
                        if _md == 2 and _lt.tm_hour < 20:
                            if _lt.tm_wday < 5:
                                _log("⚠ 当前模式 6v6：周间白天（20:00 前）通常不开放匹配"
                                     " → 已停止；建议切换 3v3 模式")
                                try:
                                    bot.safe_abort(queued=False,
                                                   reason="time_window")
                                except Exception:      # noqa: BLE001
                                    pass
                                self.status("online",
                                            "6v6 白天不开放，已停止（建议 3v3）")
                                break
                            _log("[提示] 6v6 狂野白天可能不开放（一般 20:00 后），"
                                 "匹配不到属正常；建议用 3v3")
                    except Exception:              # noqa: BLE001
                        pass
                    # 未匹配到对手属于正常情况：不算异常、不触发异常冷却
                    try:
                        bot.safe_abort(queued=False, reason="match_timeout")
                    except Exception:          # noqa: BLE001
                        pass
                    self._match_fails = getattr(self, "_match_fails", 0) + 1
                    _md2 = 1
                    try:
                        _md2 = int(getattr(bot, "mode", 1) or 1)
                    except Exception:          # noqa: BLE001
                        _md2 = 1
                    _mlim = _match_fail_limit(_md2)
                    if continuous and self._match_fails < _mlim:
                        _log("连续模式：未匹配到对手，稍后重试（%d/%d）"
                             % (self._match_fails, _mlim))
                        time.sleep(10)
                        if self._relogin():
                            bot = self.bot
                            continue
                    if _md2 == 2:
                        _log("⚠ 6v6 匹配 90 秒无对手（服务器未拒绝 45139）→ "
                             "可能 6v6 限流或队列无人；已停止，建议等待 10–15 分钟或改 3v3")
                        self.status("online", "6v6 匹配无对手，已停止；建议稍后或改 3v3")
                    else:
                        _log("连续 %d 次未匹配到对手（可能时段人数少），停止连打；"
                             "不计异常、不冷却，稍后可重新开始" % self._match_fails)
                    break
                queued = True
                self._match_fails = 0
                self._enter_fails = 0
                mode2, opp = m
                if not opp or opp == bot.uid:
                    _log("第 %d 局对手信息无效" % (rnd + 1))
                    bot.safe_abort(queued=True, reason="bad_match")
                    break
                if self.stop_event.is_set():
                    _log("收到停止请求，取消本局")
                    bot.safe_abort(queued=True, reason="user_stop")
                    break
                bot.mode = mode2 or bot.mode
                self.mode = bot.mode
                bot._bp_stop_requested = self.stop_event.is_set
                if not bot.bp(mode2, opp):
                    _log("第 %d 局 BP 失败" % (rnd + 1))
                    if getattr(bot, "_bp_no_cancel", False):
                        queued = False
                        _why = (getattr(bot, "_bp_info", {}) or {}).get("stop")
                        if _why == "match_rejected_45139":
                            import risk_guard
                            risk_guard.note_soft(self.uid, "服务器拒绝匹配（45139）", 30)
                            self._rtd("match_rejected", uid=self.uid, mode=self.mode,
                                      context="bp", entry_confirmed=True)
                            _stop_caption = "匹配被拒（45139），已停止"
                        elif _why == "missing_bans":
                            _stop_caption = ("未收到禁选通知（对手未禁选或服务器超时 90 秒），"
                                             "本轮已停止；非我方 BP 提交失败")
                        elif _why == "missing_roster":
                            _stop_caption = ("未收到对手名单（41635 对手资料），"
                                             "对手可能已取消或服务器未下发；本轮已停止")
                        else:
                            _stop_caption = "BP 连接已关闭，本轮已停止"
                    else:
                        bot.safe_abort(queued=True, reason="bp_failed")
                    self._upload_async("bp_failed")
                    break
                queued = False
                in_battle = True
                bot.stat_enter = bot.stat_enter
                _default_maxb = 480 if getattr(bot, "mode", 1) == 2 else 240
                okb = bot.battle(opp, float(cmd.get("max_battle_sec") or _default_maxb))
                in_battle = not okb
                _er0 = getattr(bot, "end_reason", "")
                # v1.5.0 AI 决策遥测：写本地 ai_events.jsonl，随日志包上传
                try:
                    _telem = getattr(bot, "_telem", None)
                    if isinstance(_telem, dict) and _telem.get("uid"):
                        _telem.pop("_edge_turns", None)
                        _sw = getattr(bot, "stat_won", None)
                        _telem.update({
                            "won": (None if _sw is None else bool(_sw)),
                            "completed": bool(okb),
                            "rounds": int(getattr(bot, "stat_rounds", 0) or 0),
                            "dur": round(float(getattr(bot, "stat_battle_sec", 0) or 0), 1),
                            "end_reason": _er0,
                            "anomaly_stop": bool(getattr(bot, "_anomaly_stop", False)),
                        })
                        _p = os.path.join(
                            getattr(log_uploader, "_UD", WORK),
                            "ai_events.jsonl")
                        try:
                            os.makedirs(os.path.dirname(_p), exist_ok=True)
                            _lines = 0
                            if os.path.isfile(_p):
                                with open(_p, encoding="utf-8") as _fh:
                                    _lines = sum(1 for _ in _fh)
                            if _lines >= 400:
                                with open(_p, encoding="utf-8") as _fh:
                                    _keep = _fh.readlines()[-200:]
                                with open(_p, "w", encoding="utf-8") as _fh:
                                    _fh.writelines(_keep)
                            with open(_p, "a", encoding="utf-8") as _fh:
                                _fh.write(json.dumps(_telem, ensure_ascii=False) + "\n")
                        except OSError:
                            pass
                except Exception:              # noqa: BLE001
                    pass
                if getattr(bot, "_risk_stop", False):
                    _risk_txt = {"too_many_invalid_skills": "技能连续无效",
                                 "switch_desync": "换宠不同步",
                                 "switch_streak": "连续换宠未出手"}.get(
                        _er0, "操作异常")
                    # v1.6.3：switch_streak 可能是战斗状态不同步，冷却降为 5 分钟
                    _risk_mins = 5 if _er0 == "switch_streak" else 60
                    try:
                        import risk_guard as _RG2
                        _RG2.note(self.uid, "风控保护：" + _risk_txt, _risk_mins)
                        _log("⚠ 本局触发风控保护（%s）→ 已自动停止并冷却 %d 分钟"
                             % (_risk_txt, _risk_mins))
                    except Exception:      # noqa: BLE001
                        pass
                    _stop_caption = "风控保护，冷却 %d 分钟" % _risk_mins
                    self.status("online", _stop_caption)
                    break
                _stopped = bool(getattr(bot, "_anomaly_stop", False))
                _res_reason = getattr(bot, "stat_reason", None)
                if _stopped and _is_proper_surrender(_res_reason):
                    # v1.9.13: 服务器 2506 reason=8 表示已按“认输”结束（不是中途退出 reason=1）；
                    # 记作正常负局，继续下一局/本轮连打。
                    _log("✅ 本局以认输结束（2506 reason=8，非中途退出）→ 按负局计入，继续")
                    self._anomaly_streak = 0
                    _stopped = False
                    _stop_caption = ""
                else:
                    _stop_caption = self._after_anomaly(self.uid, _stopped, _er0)
                    if _stopped and _res_reason not in (None, 8):
                        _log("⚠ 本局结束 reason=%s（非认输 reason=8）→ 视为中途退出风险，停止本轮"
                             % _res_reason)
                if _should_stop_after_battle(_stopped, _er0, _res_reason):
                    # v1.9.8: 异常自保护后不再自动重连/重发；先记录本局，要求用户等待后手动开始。
                    _m = _stop_caption or "本局异常自保护"
                    try:
                        self._record(bot, rnd + 1, False)
                    except Exception:                  # noqa: BLE001
                        pass
                    _log("⚠ %s → 停止连打，不自动重连/重发；建议等待 30-60 秒后手动开始" % _m)
                    self._upload_async("action_unconfirmed" if _er0 == "action_unconfirmed"
                                       else "anomaly_streak")
                    self.status("online", "异常自保护，已停止；请稍后手动开始")
                    break
                if _stop_caption:
                    self._upload_async("action_unconfirmed" if _er0 == "action_unconfirmed" else "anomaly_streak")
                    self.status("online", _stop_caption)
                    break
                if _er0 in ("disconnect_not_started", "no_battle_start"):
                    _log("第 %d 局未开战（%s）→ 不计胜负，自动重连继续"
                         % (rnd + 1,
                            "开战前断线" if _er0 == "disconnect_not_started"
                            else "服务器未下发开战"))
                    self._match_fails = 0
                    self._abnormal_streak = 0
                    if continuous and rnd + 1 < rounds:
                        time.sleep(5)
                        try:
                            self._close_bot()
                        except Exception:      # noqa: BLE001
                            pass
                        if self._relogin():
                            bot = self.bot
                            continue
                    break
                body = "完成战斗" if okb else "超时"
                _log("第 %d 局结果：%s" % (rnd + 1, body))
                self._record(bot, rnd + 1, okb)
                if okb:
                    self._abnormal_streak = 0
                if not okb:
                    self._abnormal_streak = getattr(self, "_abnormal_streak", 0) + 1
                    self._abnormal_total = getattr(self, "_abnormal_total", 0) + 1
                    if self._abnormal_total >= 3:
                        _log("[防封] 本次连打已出现 %d 局异常（认输/超时/队伍不同步等），"
                             "为保护账号自动停止；建议明天或换号再试"
                             % self._abnormal_total)
                        self.status("online", "异常局过多，已自动停止（保护账号）")
                        try:
                            bot.safe_abort(in_battle=True, reason="too_many_abnormal")
                        except Exception:      # noqa: BLE001
                            pass
                        break
                    if getattr(bot, "need_surrender", False):
                        bot.safe_abort(in_battle=True, reason="battle_timeout")
                    if continuous:
                        _log("本局异常结束，连续模式：尝试自动重连并继续")
                        time.sleep(10)
                        try:
                            self._close_bot()
                        except Exception:          # noqa: BLE001
                            pass
                        time.sleep(5)
                        if self._relogin() and rnd + 1 < rounds:
                            bot = self.bot
                            continue
                    break
                if self.stop_event.is_set() or self.pending_logout:
                    _log("收到停止请求（当前局已完成），退出连打")
                    break
                if rnd + 1 >= rounds:
                    break
                try:
                    _gd = float(__import__("os").environ.get(
                        "FLASH_INTER_GAME_DELAY", "12"))
                except ValueError:
                    _gd = 12.0
                pace = max(_gd,
                           float(__import__("os").environ.get("FLASH_ROUND_PACE", "2.0")))
                _pace_before = pace
                pace = _inter_game_pace(getattr(bot, "mode", 1), pace)
                if pace > _pace_before + 0.01:
                    _log("[节奏] 6v6 匹配保护：下一局前至少等待 %.1f 秒（配置 %.1f 秒）"
                         % (pace, _pace_before))
                _log("[节奏] 下一局前等待 %.1f 秒" % pace)
                for _ in range(int(pace * 10)):
                    if self.stop_event.is_set() or self.pending_logout:
                        break
                    time.sleep(0.1)
                if self.stop_event.is_set() or self.pending_logout:
                    _log("收到停止请求（当前局已完成），退出连打")
                    break
        except Exception as e:  # noqa: BLE001
            _log("运行异常: %r" % (str(e)[:160],))
            emit({"type": "log", "line": traceback.format_exc()[-600:]})
            try:
                bot.safe_abort(in_battle=in_battle, queued=queued, reason="exception")
            except Exception:  # noqa: BLE001
                pass
        finally:
            _sock2 = getattr(getattr(bot, "sess", None), "sock", None)
            try:
                _dead2 = (_sock2 is None) or (_sock2.fileno() < 0)
            except Exception:                  # noqa: BLE001
                _dead2 = True
            if _dead2:
                _local = getattr(bot, "_client_close_reason", None)
                if not isinstance(_local, str):
                    _local = None
                _origin = "client_abort" if _local else "connection_closed"
                _log("客户端已结束连接（%s）" % _local if _local else "会话已断开，原因未确认")
                self._rtd("session_closed", uid=int(self.uid or 0),
                          mode=int(self.mode or 1), reason=_origin, client_reason=_local)
                self._upload_async("session_closed")
                self._close_bot()
                self.status("offline", _stop_caption or "会话已断开，请检查对局状态")
            else:
                self.status("online", _stop_caption or "已停止（会话保持）")
            if self.pending_logout:
                self.pending_logout = False
                self.cmd_logout()

    def _relogin(self):
        """关闭旧会话并重新登录（返回 True=成功；10 分钟内最多 6 次）。"""
        _now = time.time()
        _times = [t for t in getattr(self, "_relogin_ts", []) if _now - t < 600]
        self._relogin_ts = _times
        if len(_times) >= 6:
            _log("⚠ 10 分钟内自动重连已达 6 次，停止重连（避免被服务器风控）；"
                 "请稍后手动重新开始")
            return False
        self._relogin_ts.append(_now)
        try:
            self._close_bot()
        except Exception:                      # noqa: BLE001
            pass
        try:
            bot = FB.FlashBot(self.uid, self.mode, self.field)
            bot.connect()
            self.bot = bot
            self.server = ""
            try:
                bot.world_load()
            except Exception:      # noqa: BLE001
                pass
            _log("自动重连成功：uid=%d pets=%d（世界数据已加载）"
                 % (self.uid, len(bot.pets)))
            self.status("online", "已自动重连")
            return True
        except Exception as e:                  # noqa: BLE001
            _log("自动重连失败：%r" % (str(e)[:100],))
            return False

    def _sess_alive(self, timeout=3.0):
        """健康检查：socket 存活且 43706 有回应。"""
        bot = self.bot
        if bot is None or getattr(bot, "sess", None) is None:
            return False
        try:
            if bot.sess.sock.fileno() < 0:
                return False
        except Exception:                      # noqa: BLE001
            return False
        try:
            bot.send(43706)
            got = bot.wait_for(lambda c, b: c == 43706, timeout, "health")
            return bool(got and got[0] == 43706)
        except Exception:                      # noqa: BLE001
            return False

    def _rtd(self, kind, **fields):
        try:
            import risk_telemetry as _RTE
            _RTE.record(kind, **fields)
        except Exception:              # noqa: BLE001
            pass

    def _upload_async(self, reason):
        """v1.6.11：风控/拒绝事件发生后立即上传日志（后台可据此打标记）。"""
        try:
            import threading as _th
            uid = int(getattr(self, "uid", 0) or 0)
            if not uid:
                return
            def _up():
                try:
                    log_uploader.try_upload(uid, {"reason": str(reason)[:60]})
                except Exception:      # noqa: BLE001
                    pass
            _th.Thread(target=_up, daemon=True).start()
        except Exception:                  # noqa: BLE001
            pass

    def _record(self, bot, round_index, battle_ok):
        try:
            self._games_since_upload = getattr(self, "_games_since_upload", 0) + 1
            if self._games_since_upload >= 1:
                self._games_since_upload = 0
                import threading as _th

                def _up(_uid=bot.uid, _mode=bot.mode):
                    log_uploader.try_upload(_uid, {"mode": _mode})
                _th.Thread(target=_up, daemon=True).start()
        except Exception:              # noqa: BLE001
            pass
        try:
            my_sp, opp_sp = [], []
            byct = getattr(bot, "_pet_by_ct", {}) or {}
            for ct in (getattr(bot, "battle_team", None) or []):
                sp = int(((byct.get(ct) or {}).get("id")) or 0)
                if sp:
                    my_sp.append(sp)
            for sp in (getattr(bot, "opp_species", {}) or {}).values():
                if sp:
                    opp_sp.append(int(sp))
            rec = {
                "session_id": os.environ.get("FLASH_GUI_SESSION"),
                "round_index": round_index,
                "end_reason": (bot.end_reason if (not battle_ok or getattr(bot, "_anomaly_stop", False))
                               else "settlement"),
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "uid": bot.uid, "mode": bot.mode, "field": bot.field,
                "enter_s": bot.stat_enter, "match_s": bot.stat_match,
                "rounds": bot.stat_rounds, "won": bot.stat_won,
                "battle_s": bot.stat_battle_sec,
                "my_species": my_sp, "opp_species": opp_sp,
            }
            with open(STATS_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            _log("[STAT] 本局记录 进巅峰=%ss 匹配=%ss 回合=%s 结果=%s"
                 % (bot.stat_enter, bot.stat_match, bot.stat_rounds,
                    "胜" if bot.stat_won else ("负" if bot.stat_won is not None else "?")))
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 命令分发 ----------------
    def handle(self, cmd):
        name = str(cmd.get("cmd") or "")
        if name == "login":
            self.cmd_login(cmd)
        elif name == "logout":
            if self.state == "running":
                self.pending_logout = True
                self.stop_event.set()
                _log("已请求退出：打完当前局后退出登录")
            else:
                self.cmd_logout()
        elif name == "start":
            self.cmd_start(cmd)
        elif name == "stop":
            self.stop_event.set()
            _log("已请求停止：打完当前局后停止（会话保持）")
        elif name == "quit":
            self.quit = True
        else:
            _log("未知命令: %s" % name)


def main():
    _clean_old_logs()
    _file_log("=" * 60)
    _file_log("[BOOT] %s python=%s exe=%s work=%s"
              % (time.strftime("%Y-%m-%d %H:%M:%S"), sys.version.split()[0],
                 sys.executable, WORK))
    d = Daemon()
    out_q = queue.Queue()

    def reader():
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            name = str(cmd.get("cmd") or "")
            if name in ("stop",):
                d.stop_event.set()
                _log("已请求停止：打完当前局后停止（会话保持）")
            elif name == "logout":
                if d.state == "running":
                    d.pending_logout = True
                    d.stop_event.set()
                    _log("已请求退出：打完当前局后退出登录")
                else:
                    d.cmd_q.put(cmd)
            elif name == "quit":
                d.quit = True
                d.stop_event.set()
                d.cmd_q.put(cmd)
            else:
                d.cmd_q.put(cmd)
        d.quit = True
        d.stop_event.set()
        d.cmd_q.put({"cmd": "quit"})

    threading.Thread(target=reader, daemon=True).start()
    emit({"type": "status", "state": "offline", "uid": 0, "msg": "守护进程就绪"})
    while not d.quit:
        try:
            cmd = d.cmd_q.get(timeout=0.4)
        except queue.Empty:
            continue
        try:
            d.handle(cmd)
        except Exception as e:  # noqa: BLE001
            _log("命令异常: %r" % (str(e)[:160],))
    d._stop_keepalive()
    d._close_bot()
    emit({"type": "status", "state": "offline", "msg": "守护进程退出"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
