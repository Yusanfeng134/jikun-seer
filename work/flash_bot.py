# -*- coding: utf-8 -*-
r"""Flash 版 3v3 全自动协议客户端（TMF，复刻 2026-11-21 capture_action 实测流程）。

流程：
  登录(带快会话重试) → 面板预热 → 45137(1,11) → 45139(1,2,0) → S2C 45141 匹配
  → 40002/2051/41635 → S2C 45143 → 45144 三段 BP → 46046 ce b/ced 等
  → S2C 2401/2502/2503 → Flash 加载握手(9414/40002/43706/2051/2441 0x0a/0x38/2404)
  → S2C 2504 开战 → 2405 出招 → 2505 回合 → 2506 结束

用法:
  python flash_bot.py [uid] [mode] [field] [max_battle_seconds]
  set FLASH_TEL_SELFTEST=1 && python flash_bot.py   离线自检埋点（不联网）
埋点: 默认写 C:\pktcap\telemetry\session_<时间>_flash_bot_<uid>_<pid>.jsonl
      环境变量 SEER_TEL_DIR 可覆盖目录（telemetry v2 支持）
"""
import json
import random
import re
import os
import sys
import time

import formation_sync as FM
from action_state import ServerActions, classify_status, classify_sign_info
from combat_health import CombatHealth
from settlement_guard import SettlementWatch
import client_paths as CP
try:                                           # 脚本引擎（可选）
    import peak_scripts as _PEAK_SCRIPTS
except Exception:                              # noqa: BLE001
    _PEAK_SCRIPTS = None

try:                                      # GBK/cp936 控制台下 emoji 不可编码时降级为 '?'
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:                         # noqa: BLE001
    pass

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402
import battle_bot as B      # noqa: E402
import battle_policy as BPOL  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")
from seerproto.battle_fsm import BattleFSM  # noqa: E402
try:
    from seerproto import battle as _SEER_BATTLE
except Exception:
    _SEER_BATTLE = None

# ---------- 统一埋点 telemetry（附加式；任何异常都不影响 bot 主流程） ----------
# 统一埋点模块在 C:\pktcap\client\telemetry.py（上面已加入 sys.path）。
# try 导入：telemetry 不可用时 _Tel/_TEL_LIB 为 None，下面所有埋点自动降级为无操作。
try:
    from telemetry import Tel as _Tel            # noqa: F401
    import telemetry as _TEL_LIB
except Exception:                                # noqa: BLE001
    _Tel = None
    _TEL_LIB = None

_TEL = None                                      # 当前会话 Tel 实例（main 创建；None=降级）
TEL_SELFTEST_DIR = os.path.join(CP.WORK, "tel_client", "flash_tel_test")  # 离线自检输出目录
TEL_CMD_SENT = frozenset((45137, 45139, 45144, 2405, 2407))    # 记 cmd_sent 的关键命令
TEL_CMD_RECV = frozenset((45137, 45141, 45139, 45144, 2405, 2407))  # 记 cmd_recv 的关键命令


def _rt(kind, **fields):
    """结构化风控埋点（失败不影响对战）。"""
    try:
        import risk_telemetry as _RTE
        _RTE.record(kind, **fields)
    except Exception:  # noqa: BLE001
        pass


class _SafeStage:
    """包装 tel.stage()：进入/退出都吞异常（埋点自身失败不能影响主流程）。"""

    __slots__ = ("_cm",)

    def __init__(self, cm):
        self._cm = cm

    def __enter__(self):
        try:
            if self._cm is not None:
                self._cm.__enter__()
        except Exception:                        # noqa: BLE001
            self._cm = None
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self._cm is not None:
                self._cm.__exit__(exc_type, exc, tb)
        except Exception:                        # noqa: BLE001
            pass
        return False                             # 业务异常照常向上抛，与埋点无关


def _stall_sample(previous, count, rnd, me, enemy, skip=False,
                  opp_shield=None, dealt_damage=False):
    """Only compare consecutive settlements of the same matchup.

    v1.9.23: ``skip`` marks a turn where our side was controlled/abnormal or
    did not act at all. We cannot lower the opponent's HP on such a turn, so it
    must not count as "no progress"; the counter resets and control turns are
    excluded from the stall window.
    v1.9.25: When opponent has active shield/barrier SignBuff (id 2/3/...),
    shield depletion or positive dealt damage into the shield counts as progress.
    """
    if not me or not enemy or not rnd:
        return None, 0
    if previous and rnd <= previous[0]:
        return previous, count
    ct, hp, maximum, _ = enemy
    if not isinstance(hp, int) or hp <= 0 or not maximum or maximum < hp:
        return None, 0
    sample = (rnd, me[0], ct, hp) if opp_shield is None else (rnd, me[0], ct, hp, int(opp_shield))
    if skip:
        return sample, 0
    if opp_shield is not None:
        if previous and len(previous) >= 5 and int(opp_shield) < int(previous[4]):
            return sample, 0
        if int(opp_shield) > 0 and dealt_damage:
            return sample, 0
    if (previous and rnd == previous[0] + 1 and previous[1:3] == sample[1:3]
            and hp >= previous[3]):
        return sample, count + 1
    return sample, 0


def can_surrender_2593(mode, turn):
    """官方规则（ControlPanelObserver.cs:106 & PetFightController.cs:332）：
    仅 6v6（mode==2）且回合数 >= 10（SURRENDERVALUE=10）时服务器受理 2593 认输。"""
    return int(mode or 0) == 2 and int(turn or 0) >= 10


def _long_stall_check(turn, elps, stall_rounds, max_seconds, stall_limit=5):
    """v1.9.10: progress-aware long-game guard.

    Do not stop merely because the round count reached 45; stop when:
      - near the battle time limit, or
      - 30+ rounds AND >180s, or
      - the opponent has made no HP progress for ``stall_limit`` consecutive
        settlements (same matchup, HP not lower).
    Returns (label, reason) or None.
    """
    try:
        _limit = float(max_seconds)
    except (TypeError, ValueError):
        _limit = 240.0
    if elps > max(45.0, _limit - 30.0):
        return ("接近单局时限 %.0f 秒" % elps, "anomaly_near_timeout")
    # v1.9.13: no fixed 30-round/180s early stop; long games continue until
    # no-progress stall, near-timeout, or a natural 2506. Surrender uses 2593 only.
    try:
        _sl = int(stall_limit)
    except (TypeError, ValueError):
        _sl = 5
    _sl = max(3, min(15, _sl))
    if stall_rounds >= _sl and turn >= 10:
        return ("连续 %d 回合无有效进展" % stall_rounds, "anomaly_long_stall")
    return None


def _zero_action_plan(state, streak, threshold, has_bench, switches_used, switch_limit):
    """v1.9.20: on zero-action, wait once; then switch to a bench pet instead of surrendering."""
    if int(streak or 0) < int(threshold or 2):
        return "wait"
    if (str(state) in ("alive", "unknown") and has_bench
            and int(switches_used or 0) < int(switch_limit or 0)):
        return "switch"
    return "abort"


BP_ROSTER_TIMEOUT = 25.0          # v1.9.19: was 15s; retry 41635 before giving up
BP_ROSTER_RETRY_AT = (4.0, 9.0, 14.0)


def _bp_roster_timeout(mode):
    """v1.9.19: 6v6 retries 41635 and waits 25s; 3v3 keeps 15s."""
    try:
        return BP_ROSTER_TIMEOUT if int(mode or 0) == 2 else 15.0
    except Exception:                  # noqa: BLE001
        return 15.0


def _match_timeout_for_mode(mode):
    """v1.9.18: 6v6 queue can silently throttle; don't wait 180s."""
    try:
        return 90.0 if int(mode or 0) == 2 else 180.0
    except Exception:                  # noqa: BLE001
        return 180.0


def _pick_allowed_alt(actor, current, pet_skills, allowed, bad, pet_bad, moves):
    """v1.9.16: choose another allowed skill when the selected one is blocked by server PP."""
    try:
        cands = []
        for sid in pet_skills or []:
            sid = int(sid or 0)
            if not sid or sid == int(current or 0):
                continue
            if not allowed(sid):
                continue
            if sid in (bad or set()) or (actor, sid) in (pet_bad or set()):
                continue
            power = int(((moves or {}).get(sid) or {}).get("power") or 0)
            cands.append((power, sid))
        if not cands:
            return 0
        cands.sort(reverse=True)
        return cands[0][1]
    except Exception:                  # noqa: BLE001
        return 0


def _zero_damage_policy(has_bench, current_alive):
    """v1.9.12: with no bench and the last pet alive, keep fighting instead of aborting."""
    if has_bench:
        return "switch"
    if current_alive:
        return "continue"
    return "abort"


def _fill_hp_fallback(ev, hp_by_ct, max_by_ct, alt_max_by_ct=None):
    """v1.9.12: when a 2505 segment has 0/0 HP, use the last known snapshot for display."""
    if not ev or len(ev) < 4:
        return ev
    ct, hp, mx, sk = ev[:4]
    if (hp or 0) or (mx or 0):
        return ev
    nh = hp_by_ct.get(ct) if hp_by_ct else None
    nm = (max_by_ct or {}).get(ct) or ((alt_max_by_ct or {}).get(ct) if alt_max_by_ct else None)
    if nh is None and not nm:
        return ev
    return (ct, nh if nh is not None else 0, nm or 0, sk)


def _parse_2504_team(bot, body):
    """Only full, known lineups are actionable. Keep the parser source for diagnostics."""
    try:
        order, bot._formation_source = FM.lineup_from_start(
            bot.uid, bot.mode, getattr(bot, "pets", None) or [], body)
        return order
    except (ValueError, TypeError, AttributeError, OverflowError):
        return []


def _tel_init(session, level=None):
    """创建会话埋点器；失败返回 None（之后所有埋点自动退化为无操作）。"""
    global _TEL
    if _TEL_LIB is None:
        return None
    lv = level or getattr(_TEL_LIB, "INFO", "INFO")
    try:
        opener = getattr(_TEL_LIB, "open_tel", None)      # v2：建不了自动 NullTel
        if opener is not None:
            try:
                _TEL = opener(session=session, level=lv, console=False)
            except TypeError:                # 老版本 open_tel 无 console 参数
                _TEL = opener(session=session, level=lv)
        else:                                    # v1：Tel(session, level)
            _TEL = _Tel(session=session, level=lv)
        return _TEL
    except Exception:                            # noqa: BLE001 - 埋点初始化永不抛
        _TEL = None
        return None


def _tel_close():
    """收尾：summary + close（异常一律吞掉），并解除实例绑定。"""
    global _TEL
    tel, _TEL = _TEL, None
    if tel is None:
        return
    try:
        tel.summary()
    except Exception:                            # noqa: BLE001
        pass
    try:
        tel.close()
    except Exception:                            # noqa: BLE001
        pass


_FRAME_FH = None


def _frame_dump(dirn, cmd, body=b""):
    """FLASH_FRAME_DUMP=1 时把每帧写到文件（官方抓包对比用）。"""
    global _FRAME_FH
    if os.environ.get("FLASH_FRAME_DUMP", "0") != "1":
        return
    try:
        if _FRAME_FH is None:
            _dir = os.path.join(CP.WORK, "runtime_logs")
            os.makedirs(_dir, exist_ok=True)
            _path = os.environ.get("FLASH_FRAME_FILE") or os.path.join(
                _dir, "frames_%d_%s.log" % (getattr(_frame_dump, "_uid", 0),
                                            time.strftime("%Y%m%d_%H%M%S")))
            _FRAME_FH = open(_path, "a", encoding="utf-8")
        _FRAME_FH.write("%s %s %s %s\n" % (time.strftime("%H:%M:%S"),
                                            dirn, cmd, (body or b"").hex()))
        _FRAME_FH.flush()
    except Exception:                          # noqa: BLE001
        pass


def _tel(fn, *args, **kwargs):
    """安全调用埋点方法：实例缺失/属性缺失/写盘失败一律吞掉，返回 None。"""
    tel = _TEL
    if tel is None:
        return None
    try:
        return getattr(tel, fn)(*args, **kwargs)
    except Exception:                            # noqa: BLE001 - 埋点绝不拖垮 bot
        return None


def _tel_stage(name):
    """安全 stage 上下文：tel 不可用/不支持时退化为空上下文。"""
    tel = _TEL
    cm = None
    if tel is not None:
        try:
            cm = tel.stage(name)
        except Exception:                        # noqa: BLE001
            cm = None
    return _SafeStage(cm)


def _tel_hex(v):
    """catchTime/uid → 8 位大写 hex 字符串（埋点里统一格式）。"""
    try:
        return "%08X" % (int(v) & 0xFFFFFFFF)
    except Exception:                            # noqa: BLE001
        return str(v)


def _tel_hp_map(hp):
    """BattleFSM.state.hp（{catchTime: HP}）→ JSON 友好的 {hex: HP}。"""
    out = {}
    try:
        for ct, v in (hp or {}).items():
            out[_tel_hex(ct)] = v
    except Exception:                            # noqa: BLE001
        return {}
    return out


RATE_FILE = os.environ.get("PEAK_RATE_FILE") or os.path.join(CP.WORK, "peak_rate.json")
# ---------- 出招节奏（v1.0.8 提速，可用环境变量覆盖） ----------
ACTION_MIN = float(os.environ.get("FLASH_ACTION_MIN", "0.35"))
ACTION_MAX = float(os.environ.get("FLASH_ACTION_MAX", "0.8"))
FIRST_MIN = float(os.environ.get("FLASH_FIRST_MIN", "0.8"))
FIRST_MAX = float(os.environ.get("FLASH_FIRST_MAX", "1.5"))
BP_STAGE = float(os.environ.get("FLASH_BP_STAGE", "0.35"))
ROUND_PACE = float(os.environ.get("FLASH_ROUND_PACE", "2.0"))
MAX_PER_HOUR = int(os.environ.get("PEAK_MAX_PER_HOUR", "12"))
MIN_GAP = float(os.environ.get("PEAK_MIN_GAP", "60"))


class PeakRateLimiter:
    """进巅峰频率限制：每小时最多 N 次、两次间隔 >= MIN_GAP 秒（防禁赛）。"""

    def __init__(self, path=RATE_FILE, max_per_hour=None, min_gap=None):
        self.path = path
        self.max_per_hour = int(max_per_hour if max_per_hour else MAX_PER_HOUR)
        self.min_gap = float(min_gap if min_gap else MIN_GAP)
        self.entries = []
        try:
            self.entries = list(json.load(open(path, encoding="utf-8")).get("entries", []))
        except Exception:
            self.entries = []

    def _prune(self):
        now = time.time()
        self.entries = [t for t in self.entries if now - t < 3600]

    def check(self):
        """返回 (ok, 原因)。ok=False 时调用方必须放弃进巅峰。"""
        self._prune()
        now = time.time()
        if len(self.entries) >= self.max_per_hour:
            wait = 3600 - (now - self.entries[0])
            return False, "每小时上限 %d 次，需等待 %d 秒" % (self.max_per_hour, int(wait))
        if self.entries and now - max(self.entries) < self.min_gap:
            wait = self.min_gap - (now - max(self.entries))
            return False, "两次进巅峰间隔不足，需等待 %d 秒" % int(wait)
        return True, ""

    def wait_seconds(self):
        """距离下一次允许进巅峰还需等待多少秒（0=现在可以）。"""
        self._prune()
        now = time.time()
        wait = 0.0
        if len(self.entries) >= self.max_per_hour:
            wait = max(wait, 3600 - (now - self.entries[0]))
        if self.entries:
            wait = max(wait, self.min_gap - (now - max(self.entries)))
        return max(0.0, wait)

    def record(self):
        self._prune()
        self.entries.append(time.time())
        try:
            json.dump({"entries": self.entries}, open(self.path, "w", encoding="utf-8"),
                      ensure_ascii=False)
        except OSError:
            pass


CRED_MAP = {
    926097051: os.path.join(CP.WORK, "cred_926097051_fresh.json"),
    916411792: os.path.join(CP.WORK, "cred_916411792_fresh.json"),
    919067599: os.path.join(CP.WORK, "cred_919067599_fresh.json"),
    918384667: os.path.join(CP.WORK, "cred_918384667_fresh.json"),
}
SERVER_CACHE = os.path.join(CP.WORK, "home_server_cache.json")


def _bp_primary(pets):
    """初始化两组 pet_info 之间有 4 字节的第二组数量。无偏移数据时按前六位。"""
    primary = set()
    prev = None
    for pet in pets[:6]:
        if (prev and prev.get("start") is not None and prev.get("len") is not None
                and pet.get("start") is not None
                and pet["start"] > prev["start"] + prev["len"]):
            break
        primary.add(pet.get("catchTime"))
        prev = pet
    return primary


def _full_level(pet):
    try:
        return int(pet.get("level") or 0) >= 100
    except (TypeError, ValueError):
        return False


def _lineup_issue(pets, mode):
    """Check the original primary bag before any BP filtering."""
    if not pets:
        return ""
    # A 6v6 draft must still offer six unique pets after three opposing bans.
    need = 9 if mode == 2 else 3
    good = len({p["catchTime"] for p in pets if p.get("catchTime") and _full_level(p)})
    if good < need:
        if mode == 2:
            return "6v6 满级精灵不足，需至少 9 只满级精灵（当前 %d 只，禁用 3 只后出战 6 只）" % good
        return "满级精灵不足（满级 %d / 需要 %d），请先调整出战阵容" % (good, need)
    primary = _bp_primary(pets)
    bad = sum(p.get("catchTime") in primary and not _full_level(p) for p in pets[:6])
    if bad:
        return "主背包前 6 个出战位含 %d 只未满级精灵，请先调整出战阵容" % bad
    return ""


def _match_refusal_context(mode):
    hour = time.localtime().tm_hour
    outside = hour < 20 if mode == 2 else (hour < 11 or hour >= 23)
    return "outside_typical_window" if outside else "unconfirmed"


def _hp_state(pet):
    """Return ok / damaged / dead / unknown for a bag pet."""
    hp = pet.get("hp") if isinstance(pet, dict) else None
    mx = pet.get("maxHp") if isinstance(pet, dict) else None
    if not isinstance(hp, int) or not isinstance(mx, int) or mx <= 0:
        return "unknown"
    if hp <= 0:
        return "dead"
    if hp < mx:
        return "damaged"
    return "ok"


def _bp_finalize(mode, pets, opponents, banned, picks, bans, score, unavailable=None):
    """策略、脚本和 GUI 预设共用的提交校验；unavailable=阵亡/0HP/未知宠，不参与选出战。"""
    need, nban = {1: (3, 2), 2: (6, 3)}[mode]
    issue = _lineup_issue(pets, mode)
    if issue and mode == 2:
        raise ValueError(issue)
    excluded = set(banned) | set(unavailable or ())
    eligible = {p["catchTime"]: p for p in pets
                if p.get("catchTime") and p["catchTime"] not in excluded
                and ("level" not in p or _full_level(p))}
    pool = sorted(eligible, key=lambda ct: score(eligible[ct]), reverse=True)
    order = list(dict.fromkeys(ct for ct in [*picks, *pool] if ct in eligible))
    if len(order) < need:
        if unavailable:
            raise ValueError("可用精灵不足（排除阵亡/0HP/未知 %d 只）" % len(unavailable))
        raise ValueError("可选精灵不足")
    if mode == 1:
        # 3v3 实测后备首发易触发默认阵容，后备仍可在第三阶段提交。
        primary = _bp_primary(pets)
        lead = next((ct for ct in order if ct in primary), None)
        if lead is None:
            raise ValueError("没有可用的主背包首发")
        order.remove(lead)
        order.insert(0, lead)
    targets = dict.fromkeys(p["catchTime"] for p in opponents if p.get("catchTime"))
    chosen = list(dict.fromkeys(ct for ct in [*bans, *targets] if ct in targets))
    if len(chosen) < nban:
        raise ValueError("对手可禁精灵不足")
    return order[:need], chosen[:nban]


def parse_opp_pets_ex(body):
    """解析 S2C 41635 对手宠物：catchTime/level/species（species 在 catchTime+8）。

    注意：部分记录不是 4 字节对齐（前置字段长度可变），因此按字节扫描。
    """
    out = []
    seen = set()
    for i in range(0, max(0, len(body) - 16)):
        try:
            v = B.u32(body, i)
        except Exception:
            continue
        if not (0x40000000 <= v <= 0x7FFFFFFF) or v in seen:
            continue
        b4 = B.u32(body, i + 4)
        lvl = B.u32(body, i + 12)
        species = B.u32(body, i + 8)
        if not (1 <= b4 <= 20 and 1 <= lvl <= 100 and 1 <= species <= 10000):
            continue
        seen.add(v)
        out.append({"catchTime": v, "level": lvl, "species": species})
    out.sort(key=lambda p: -p["level"])
    return out


def _load_server_cache():
    try:
        return json.load(open(SERVER_CACHE, encoding="utf-8"))
    except Exception:
        return {}


def _save_server_cache(uid, ip, port):
    try:
        data = _load_server_cache()
        data[str(uid)] = [str(ip), int(port)]
        json.dump(data, open(SERVER_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def _leveldb_latest_token(uid):
    """从官方客户端 LevelDB 读取指定 uid 的最新 refreshToken/duid。"""
    import glob
    base = os.path.expandvars(r"%USERPROFILE%\AppData\LocalLow\taomee\赛尔号\Vuplex.WebView\chromium-cache\Local Storage\leveldb")
    pat = re.compile(rb'\{[^{}]{0,400}?"expireDat"[^{}]{0,400}?\}')
    best = None
    for fn in glob.glob(os.path.join(base, "*")):
        if not (fn.endswith(".log") or fn.endswith(".ldb")):
            continue
        try:
            data = open(fn, "rb").read()
        except OSError:
            continue
        for m in pat.finditer(data):
            try:
                j = json.loads(m.group(0).decode("utf-8", "replace"))
            except Exception:
                continue
            if str(j.get("uid")) != str(uid) or not j.get("refreshTokenString"):
                continue
            exp = int(j.get("expireDat") or 0)
            if best is None or exp >= best[0]:
                best = (exp, j["refreshTokenString"], j.get("duid") or "CXMzePfDZBktReYzFxdHK13X3nSmMWiV")
    return (best[1], best[2]) if best else None


SERVER = os.environ.get("FLASH_SERVER") or "101.35.207.167:1278"
WARMUP = [
    (45798, bytes.fromhex(
        "000000130000000100000002000000030000006400000005000000060000000700000008"
        "000000090000002c0000000e000000690000003300000014000000660000001b0000001c"
        "0000001d0000001e")),
    (45777, b""), (45824, (0).to_bytes(4, "big")), (45773, b""),
    (47342, b""), (47343, b""), (47309, b""), (47334, b""), (47335, b""),
]
QUERY46046 = B.QUERY46046


def log(msg):
    try:
        msg = CP.mask_sensitive(msg)
    except Exception:                          # noqa: BLE001
        pass
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def _dump_frame(tag, data, note=""):
    """战斗帧转储（仅 FLASH_DUMP_BATTLE=1 时写文件）。"""
    try:
        if os.environ.get("FLASH_DUMP_BATTLE", "0") != "1":
            return
        _dir = os.path.join(CP.WORK, "userdata")
        os.makedirs(_dir, exist_ok=True)
        _fp = os.path.join(_dir, "last_battle_frames.txt")
        with open(_fp, "a", encoding="utf-8") as fh:
            fh.write("%s %s %s\n" % (time.strftime("%H:%M:%S"), tag,
                                      bytes(data).hex()))
    except Exception:                          # noqa: BLE001
        pass


def gui_stop_requested():
    flag = os.environ.get("FLASH_GUI_STOP_FILE")
    return bool(flag and os.path.isfile(flag))


class AccountBusyError(RuntimeError):
    """角色数据不完整：账号可能正在其它客户端（雷小伊/官方）在线，禁止重登。"""


class FlashBot:
    def __init__(self, uid, mode=2, field=11):
        self.uid = uid
        self.mode = mode
        self.field = field
        self.cred_path = CRED_MAP.get(uid) or os.path.join(CP.WORK, "cred_%d_fresh.json" % uid)
        self.sess = None
        self.buf = b""
        self.events = []
        self.pending = []
        self.need_surrender = False
        self.stat_enter = None
        self.stat_match = None
        self.stat_rounds = 0
        self.stat_won = None
        self.stat_reason = None      # v1.9.13 2506 reason（8=认输，1=中途退出）
        self.stat_battle_sec = 0.0
        self._policy = None
        self.core_pet = 0          # 核心宠（数组内评分最高，压轴出场）

    @property
    def policy(self):
        if self._policy is None:
            try:
                self._policy = BPOL.get_policy()
                try:
                    import client_paths as _CPm
                    _ms_path = os.path.join(_CPm.WORK, "match_stats.jsonl")
                    _th = self._policy.load_matchup([_ms_path])
                    if _th:
                        log("⚑ 对战记忆：%d 个历史高胜率对手物种（将优先克制技能）"
                            % len(_th))
                except Exception:              # noqa: BLE001
                    pass
            except Exception as e:
                log("策略库加载失败: %r" % (str(e)[:80],))
                self._policy = False
        return self._policy or None

    # ---------- 网络 ----------
    def refresh(self):
        """优先使用仍在有效期内的缓存 token；过期才刷新（刷新 token 可能被单次消费）。"""
        cred = json.load(open(self.cred_path, encoding="utf-8"))
        now = time.time()
        tok = cred.get("token")
        ts = float(cred.get("token_ts") or 0)
        # 每次都要新 token：网关 LIST 会消费 token，缓存 token 再用于 LIST 会被静默拒绝
        # （刷新失败时下面会尝试 LevelDB 的 refreshToken，再失败才退回缓存 token）
        res, err = C.refresh_token(str(self.uid), cred["refresh_token"], cred["duid"], "20210906002")
        if res:
            cred["token"] = res["token"]
            cred["token_ts"] = now
            cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
            json.dump(cred, open(self.cred_path, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            return res["token"]
        # 刷新失败 → 尝试从本机官方客户端 LevelDB 取最新 refreshToken（用户重新登录后有效）
        try:
            _ldb = _leveldb_latest_token(self.uid)
        except Exception:
            _ldb = None
        if _ldb:
            _rt2, _duid2 = _ldb
            _r2, _e2 = C.refresh_token(str(self.uid), _rt2, _duid2, "20210906002")
            if _r2:
                cred["token"] = _r2["token"]
                cred["token_ts"] = now
                cred["refresh_token"] = _r2.get("refresh_token") or _rt2
                cred["duid"] = _duid2
                json.dump(cred, open(self.cred_path, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=1)
                log("LevelDB token 刷新成功")
                return _r2["token"]
        if tok:
            log("刷新失败（%s），尝试使用缓存 token" % err)
            return tok
        raise RuntimeError("refresh fail: %s" % err)

    def connect(self, server=None):
        with _tel_stage("login.token"):          # token 刷新
            tok = self.refresh()
        if server is not None:
            os.environ["_FLASH_FORCE_SERVER"] = "%s:%d" % (server[0], int(server[1]))
        # 网关握手：失败自动重试（list no response 是常见瞬态故障）
        host, port = SERVER.rsplit(":", 1)
        last_err = None
        gw_servers = []
        for attempt in range(1, 5):
            try:
                with _tel_stage("login.gateway"):
                    _gw = C.gateway_handshake(tok, uid=self.uid)
                try:
                    gw_servers = list(_gw[1]) if _gw and _gw[1] else []
                except Exception:
                    gw_servers = []
                last_err = None
                break
            except Exception as e:               # noqa: BLE001
                last_err = e
                log("网关握手失败（第 %d/4 次）：%s" % (attempt, str(e)[:60]))
                time.sleep(2.0)
        if last_err is not None:
            raise RuntimeError("网关握手多次失败: %s" % last_err)
        # 候选游戏服：优先用网关动态返回的服务器列表（服务器迁移/维护后固定 IP 会失效）
        _explicit = os.environ.pop("_FLASH_FORCE_SERVER", None) or os.environ.get("FLASH_SERVER")
        cands = []
        if gw_servers:
            for _s in gw_servers:
                try:
                    cands.append((str(_s[0]), int(_s[1])))
                except Exception:
                    pass
        if _explicit:
            h, pp = _explicit.rsplit(":", 1)
            _pair = (h, int(pp))
            if _pair not in cands:
                cands.insert(0, _pair)
            else:
                cands.remove(_pair)
                cands.insert(0, _pair)
        if not cands:
            h, pp = SERVER.rsplit(":", 1)
            cands = [(h, int(pp))]
        log("游戏服候选: %d 个（仅连首台，防扫描）" % len(cands))
        # v1.0.55：真实客户端只连网关返回的首台服务器；多服扫描是明显异常特征
        if os.environ.get("FLASH_SERVER_SCAN", "0") != "1" and cands:
            _first = cands[0]
            cands = [_first]
            log("登录模式：直连网关首台服务器（已脱敏，防多服扫描特征）")
        last_err = None
        best = None                      # 兜底：宠物数最多的服务器
        for attempt in range(1, 3):
            for _idx, (_ip, _port) in enumerate(cands):
                try:
                    with _tel_stage("login.game_login"):  # 游戏服登录 + init 帧
                        self.sess, _ = C.game_login(tok, (_ip, _port), uid=self.uid, timeout=20.0)
                except Exception as e:           # noqa: BLE001
                    last_err = e
                    log("游戏服登录失败 %s:%d（第 %d/2 轮）：%s"
                        % (_ip, _port, attempt, str(e)[:60]))
                    time.sleep(0.8)
                    continue
                # 判断是否本号主服：init 里宠物多才是完整角色数据
                try:
                    _e, _pets = parse_pet_segments(self.sess.init_body)
                except Exception:
                    _pets = []
                log("游戏服登录成功（初始化 %d 字节，宠物 %d 只）"
                    % (len(self.sess.init_body), len(_pets)))
                if best is None or len(_pets) > best[0]:
                    best = (len(_pets), _ip, _port, self.sess)
                if len(_pets) >= 5:
                    self.sess = best[3]
                    self.used_server = (best[1], best[2])
                    last_err = None
                    break
                # 数据不完整 → 换下一个服务器
                try:
                    self.sess.sock.close()
                except OSError:
                    pass
                self.sess = None
                time.sleep(0.5)
            if last_err is None:
                break
            time.sleep(1.0)
        if last_err is None and self.sess is None and best is not None:
            if best[0] < 5:
                log("⚠ 所有服务器角色数据均不完整（pets=%d）：账号可能正在其它客户端登录（顶号），本次不重登" % best[0])
                try:
                    best[3].sock.close()
                except OSError:
                    pass
                raise AccountBusyError("incomplete_init pets=%d" % best[0])
            self.sess = best[3]
            self.used_server = (best[1], best[2])
            log("所有服务器 init 均不完整，使用宠物最多的服务器: %s:%d pets=%d"
                % (best[1], best[2], best[0]))
        if last_err is not None:
            if best is not None and best[0] < 5:
                raise AccountBusyError("incomplete_init pets=%d" % best[0])
            raise RuntimeError("游戏服登录多次失败: %s" % last_err)
        self.buf = b""
        end, pets = parse_pet_segments(self.sess.init_body)
        self.pets = pets
        self._load_speed_stats(pets)
        _tel("event", "login", "init_ok", init_bytes=len(self.sess.init_body),
             pets=len(pets), server=SERVER)
        _us = getattr(self, "used_server", None)
        try:                              # v1.7.1 网络/IP 哈希（不存明文）
            import risk_telemetry as _RTE
            _srv = _us or (None, None)
            _RTE.net_context(uid=int(self.uid or 0),
                             server_ip=_srv[0] or "",
                             server_port=_srv[1] or 0,
                             sock=getattr(self.sess, "sock", None))
            _RTE.net_context_async(uid=int(self.uid or 0))
        except Exception:                 # noqa: BLE001
            pass
        log("登录成功（初始化 %d 字节，宠物 %d 只）"
            % (len(self.sess.init_body), len(pets)))
        # v1.0.56：世界数据加载（照官方客户端登录后序列，降低指纹差异）
        try:
            self.world_load()
        except Exception:                      # noqa: BLE001
            pass
        try:
            _ip = os.path.join(CP.WORK, "init_%d.bin" % self.uid)
            with open(_ip, "wb") as _fh:
                _fh.write(self.sess.init_body)
            log("[初始化] 已保存初始化数据 %s（%d 字节）"
                % (os.path.basename(_ip), len(self.sess.init_body)))
        except Exception:                          # noqa: BLE001
            pass
        try:
            if os.environ.get("FLASH_INIT_LOG", "1") != "0":
                _end2, _pets2 = parse_pet_segments(self.sess.init_body)
                log("[初始化] 解析 宠物=%d 剩余=%d" % (len(_pets2), len(self.sess.init_body) - _end2))
                for _p in _pets2:
                    _sk = [self.skill_name(s) for s in (_p.get("skills") or []) if s]
                    _nm0 = self.species_name(_p.get("id") or 0)
                    log("  [初始化] %s 技能=%s" % (_nm0, ",".join(_sk)))
        except Exception:                          # noqa: BLE001
            pass
        try:
            _roster = []
            for _p in pets:
                _ct = int(_p.get("catchTime") or 0)
                _sp = int(_p.get("id") or 0)
                if _ct and _sp:
                    _roster.append(self.species_name(_sp))
            if _roster:
                log("[阵容] uid=%d %s" % (self.uid, ";".join(_roster)))
            try:
                _lv = [int(p.get("level") or 0) for p in pets]
                log("[阵容等级] %s（%d 只）"
                    % (",".join(str(x) for x in _lv), len(_lv)))
                _bad = [p for p in pets if int(p.get("level") or 0) < 100]
                if _bad:
                    _parts = []
                    for _p in _bad[:8]:
                        _ct = int(_p.get("catchTime") or 0)
                        _lv = int(_p.get("level") or 0)
                        _nm = self.pet_name_by_ct(_ct)
                        _parts.append("%s(%d级)" % (_nm, _lv))
                    log("⚠ 背包中有 %d 只非满级精灵：%s；巅峰要求出战阵容全满级，"
                        "如遇 45137 被拒请先更换阵容"
                        % (len(_bad), "、".join(_parts)))
            except Exception:                      # noqa: BLE001
                pass
        except Exception:                          # noqa: BLE001
            pass

    def send(self, cmd, body=b""):
        C.send_cmd(self.sess, cmd, body)
        _frame_dump._uid = getattr(self, "uid", 0)
        _frame_dump("C2S", int(cmd), body)
        self.events.append((round(time.time(), 2), "C", cmd, len(body)))
        if cmd in TEL_CMD_SENT:
            _tel("cmd_sent", int(cmd), body.hex()[:60], len(body))

    def read_frames(self, seconds):
        self._rx_info = [0, 0, 0]  # bytes, non-timeout errors, malformed frames
        end = time.time() + seconds
        out = []
        self.sess.sock.settimeout(0.2)
        while time.time() < end:
            try:
                d = self.sess.sock.recv(65536)
            except TimeoutError:
                continue
            except ConnectionError:
                self._rx_info[1] += 1
                return out, True
            except Exception:
                self._rx_info[1] += 1
                continue
            if not d:
                return out, True
            self._rx_info[0] += len(d)
            self.buf += d
            i = 0
            while i + 4 <= len(self.buf):
                ln = int.from_bytes(self.buf[i:i + 4], "big")
                if ln < 17 or i + ln > len(self.buf):
                    break
                try:
                    info = fc.unpack_frame(self.buf[i:i + ln], self.sess.key)
                except Exception:
                    self._rx_info[2] += 1
                    i += ln
                    continue
                i += ln
                _body = info.get("body") or b""
                _cmd0 = int(info.get("cmd") or 0)
                _sys_kw = ("禁赛", "处罚", "逃跑", "封号", "违规", "警告",
                           "限制", "冻结", "封停", "解封", "禁止", "异常登录",
                           "验证", "顶号", "踢出", "下线", "安全模式",
                           "服务器拒绝", "未开放")
                for _kw in _sys_kw:
                    if _kw.encode("utf-8") in _body:
                        try:
                            _txt = _body.decode("utf-8", "ignore")[:300]
                            log("  ⚠ 系统消息: %s" % _txt[:120])
                        except Exception:
                            _txt = ""
                        _tel("event", "guard", "system_msg",
                             keyword=_kw, size=len(_body))
                        try:
                            import risk_telemetry as _RTE2
                            _RTE2.record(
                                "system_message",
                                uid=int(getattr(self, "uid", 0) or 0),
                                cmd=_cmd0, keyword=_kw, text=_txt,
                                body_len=len(_body),
                                severity=("high" if _kw in (
                                    "禁赛", "处罚", "封号", "违规", "冻结",
                                    "封停", "限制", "禁止", "异常登录",
                                    "安全模式", "服务器拒绝") else "info"))
                        except Exception:      # noqa: BLE001
                            pass
                        if _kw in ("禁赛", "处罚", "封号", "违规"):
                            _tel("banned_suspect", "系统消息:%s" % _kw, len(_body))
                        break
                _cmd = info.get("cmd")
                _frame_dump._uid = getattr(self, "uid", 0)
                _frame_dump("S2C", int(_cmd), _body)
                if _cmd in TEL_CMD_RECV:
                    _tel("cmd_recv", int(_cmd), len(_body))
                out.append((_cmd, _body))
            self.buf = self.buf[i:] if i else self.buf
        return out, False

    def wait_for(self, pred, seconds, label=""):
        end = time.time() + seconds
        while time.time() < end:
            frames, closed = self.read_frames(0.5)
            for c, b in frames:
                if pred(c, b):
                    return c, b
            if closed:
                log("socket closed while waiting %s" % label)
                return None, None
        return None, None

    # ---------- 安全退出（防禁赛） ----------
    def safe_abort(self, in_battle=False, queued=False, reason=""):
        """用协议内的正常命令退出，而不是直接断线（断线=逃跑/掉线，会累计禁赛）。"""
        self._client_close_reason = reason or "safe_abort"
        _tel("error", "abort", "safe_abort", in_battle=bool(in_battle),
             queued=bool(queued), reason=reason or "")
        try:
            if in_battle:
                log("  [safe-abort] 发送认输 2593（reason=%s，不发送 2594）" % reason)
                try:
                    self.send(2593, b"")
                    time.sleep(0.5)
                except OSError:
                    pass
                self.read_frames(2.0)
            elif queued:
                log("  [safe-abort] 发送取消匹配 45139(op=2)（reason=%s）" % reason)
                try:
                    self.send(45139, (2).to_bytes(4, "big") + self.mode.to_bytes(4, "big") + b"\x00" * 4)
                except OSError:
                    pass
                self.read_frames(1.5)
        finally:
            if self.sess is None:
                return
            try:
                self.sess.sock.shutdown(2)
            except OSError:
                pass
            try:
                self.sess.sock.close()
            except OSError:
                pass

    # ---------- 阶段 ----------
    def enter_peak_fast(self, tries=int(os.environ.get("FLASH_TRIES", "3"))):
        """登录 + 预热 + 45137，直到拿到快会话（回执 <20s）。"""
        with _tel_stage("peak.enter"):
            return self._enter_peak_fast(tries)

    def peak_preheat(self):
        """巅峰面板预热（真实客户端在 45137 前必发；缺失会导致 45139 被拒）。"""
        if os.environ.get("FLASH_PEAK_PREHEAT", "1") == "0":
            return
        # v1.0.32：官方抓包显示进入巅峰前只发 43706 + 46046(0xceb)
        if os.environ.get("FLASH_PEAK_PREHEAT_LEGACY", "0") != "1":
            try:
                self.send(43706)
                self.read_frames(0.25)
            except Exception:                  # noqa: BLE001
                pass
            try:
                self.send(46046, bytes.fromhex("0000000100000ceb"))
                self.read_frames(0.20)
            except Exception:                  # noqa: BLE001
                pass
            # v1.0.43：官方 6v6 进场前还有一次三点状态查询 + 再开面板
            if int(getattr(self, "mode", 1) or 1) == 2:
                try:
                    self.send(46046, bytes.fromhex(
                        "00000003000040f100018951000040f2"))
                    self.read_frames(0.20)
                    # 官方 6v6 专用：42285(4) 选择狂野模式（3v3 抓包无此帧）
                    self.send(42285, (4).to_bytes(4, "big"))
                    self.read_frames(0.20)
                    self.send(46046, bytes.fromhex("0000000100000ceb"))
                    self.read_frames(0.15)
                except Exception:              # noqa: BLE001
                    pass
                log("[巅峰] 官方序列预开面板（6v6：43706+ceb+三点查询+ceb）")
            else:
                log("[巅峰] 官方序列预开面板（43706 + 46046/ceb）")
            return
        try:
            _seq = json.load(open(CP.resource("peak_preheat.json"),
                                  encoding="utf-8"))
        except Exception:                          # noqa: BLE001
            return
        for _item in _seq:
            try:
                _cmd = int(_item[0])
                _body = bytes.fromhex(_item[1] or "")
            except Exception:                      # noqa: BLE001
                continue
            try:
                self.send(_cmd, _body)
            except Exception:                      # noqa: BLE001
                continue
            time.sleep(0.03)
            try:
                self.read_frames(0.05)
            except Exception:                      # noqa: BLE001
                pass
        log("[巅峰] 面板预热已发送（%d 帧）" % len(_seq))

    def pre_battle_heal(self):
        """赛前回血/状态检查：读背包 HP；受损/阵亡/未知都要处理。

        v1.9.8:
        - 不再把 0/0 或缺失 HP 当满血；满血必须拿到权威 hp==maxHp；
        - 阵亡/未知未消除时不进入巅峰（避免带 0HP 宠开局/被 BP 选中）；
        - 记录快照，供 BP 排除阵亡/0HP/未知宠；
        - 不虚报“全员满血”。
        """
        _pe = os.environ.get("FLASH_PRE_HEAL", "1")
        self._unavailable_pets = set()
        self._heal_snapshot = {}
        self._heal_counts = {}
        if _pe == "0":
            log("[HEAL] 赛前回血已关闭（设置页可开启）")
            return True
        try:
            from seerproto import bags as _SB
        except Exception as _e:                    # noqa: BLE001
            log("[HEAL] 背包解析模块不可用，暂停进入巅峰: %r" % (str(_e)[:100],))
            return False
        try:
            def _read_bag(timeout=5.0):
                self.send(43706)
                bag = None
                end = time.time() + timeout
                while time.time() < end:
                    frames, closed = self.read_frames(0.4)
                    for c, b in frames:
                        if c == 43706 and len(b) > 100:
                            bag = b
                        else:
                            self.pending.append((c, b))
                    if bag or closed:
                        break
                if not bag:
                    return None
                try:
                    info = _SB.decode_backpack_response(bag)
                except Exception:                  # noqa: BLE001
                    return None
                return [p for g in (info.get("groups") or [])
                        for p in (g.get("pets") or [])]

            def _snapshot(pets):
                snap = {}
                for p in (pets or []):
                    try:
                        ct = int(p.get("catchTime") or 0)
                    except (TypeError, ValueError):
                        ct = 0
                    if not ct:
                        continue
                    snap[ct] = {"hp": p.get("hp"), "maxHp": p.get("maxHp"),
                                "state": _hp_state(p)}
                for p in (getattr(self, "pets", None) or []):
                    try:
                        ct = int(p.get("catchTime") or 0)
                    except (TypeError, ValueError):
                        ct = 0
                    if ct and ct not in snap:
                        snap[ct] = {"hp": None, "maxHp": None, "state": "unknown"}
                return snap

            def _counts(snap):
                c = {"ok": 0, "damaged": 0, "dead": 0, "unknown": 0}
                for v in snap.values():
                    k = v.get("state") or "unknown"
                    c[k] = c.get(k, 0) + 1
                return c

            def _apply(snap):
                self._heal_snapshot = snap
                self._heal_counts = _counts(snap)
                crit = {ct for ct, v in snap.items()
                        if v.get("state") in ("dead", "unknown")}
                self._unavailable_pets = crit
                return crit

            def _fmt(c):
                return "满血 %d / 受损 %d / 阵亡 %d / 未知 %d" % (
                    c.get("ok", 0), c.get("damaged", 0),
                    c.get("dead", 0), c.get("unknown", 0))

            pets = _read_bag()
            if pets is None:
                log("[HEAL] 背包数据未返回，重试一次…")
                pets = _read_bag(timeout=6.0)
            if pets is None:
                log("[HEAL] 赛前检查：未取到背包数据（暂停进入巅峰）")
                self._unavailable_pets = set(
                    int(p.get("catchTime") or 0)
                    for p in (getattr(self, "pets", None) or [])
                    if p.get("catchTime"))
                return False
            snap = _snapshot(pets)
            crit = _apply(snap)
            c = _counts(snap)
            self._heal_counts = c
            log("[HEAL] 赛前状态：%s（共 %d）" % (_fmt(c), len(snap)))
            if not (c["damaged"] or c["dead"] or c["unknown"]):
                log("[HEAL] 全员满血（%d 只，权威 HP）" % len(snap))
                return True
            bad_n = c["damaged"] + c["dead"] + c["unknown"]
            log("[HEAL] 赛前检查：%d 只未满/异常，发送 2306 全体治疗…" % bad_n)
            for attempt in (1, 2, 3):
                self.send(2306)
                ack = False
                end = time.time() + 4.0
                while time.time() < end:
                    frames, closed = self.read_frames(0.4)
                    for c2, b2 in frames:
                        if c2 == 2306:
                            ack = True
                        else:
                            self.pending.append((c2, b2))
                    if ack or closed:
                        break
                log("[HEAL] 2306 治疗回执: %s（第 %d 次）"
                    % ("有" if ack else "无", attempt))
                time.sleep(0.35)
                pets2 = _read_bag()
                if pets2 is None:
                    continue
                snap = _snapshot(pets2)
                crit = _apply(snap)
                c = _counts(snap)
                self._heal_counts = c
                log("[HEAL] 2306 后状态：%s" % _fmt(c))
                if not (c["damaged"] or c["dead"] or c["unknown"]):
                    log("[HEAL] 赛前回血成功（原 %d 只异常，全部满血）" % bad_n)
                    return True
            # 2306 未完全恢复 → 尝试 47136 免费治疗
            try:
                self.send(47136, b"")
                _end = time.time() + 4.0
                while time.time() < _end:
                    _hf, _cl = self.read_frames(0.4)
                    for _c2, _b2 in _hf:
                        if _c2 != 47136:
                            self.pending.append((_c2, _b2))
                    if _cl:
                        break
                log("[HEAL] 已尝试 47136 免费治疗")
                time.sleep(0.35)
                pets3 = _read_bag(timeout=6.0)
                if pets3 is not None:
                    snap = _snapshot(pets3)
                    crit = _apply(snap)
                    c = _counts(snap)
                    self._heal_counts = c
                    log("[HEAL] 47136 后状态：%s" % _fmt(c))
                    if not (c["damaged"] or c["dead"] or c["unknown"]):
                        log("[HEAL] 47136 免费治疗成功（全员满血）")
                        return True
            except Exception as _e:                # noqa: BLE001
                log("[HEAL] 47136 免费治疗异常（忽略）: %r" % (str(_e)[:80],))
            crit = {ct for ct, v in (self._heal_snapshot or {}).items()
                    if v.get("state") in ("dead", "unknown")}
            self._unavailable_pets = crit
            c = self._heal_counts or {}
            if crit:
                log("[HEAL] 仍有 %d 只阵亡/未知，暂停进入巅峰（不选 0HP 宠出战）"
                    % len(crit))
                return False
            log("[HEAL] 仍有 %d 只受损（无阵亡/未知），继续；不虚报满血"
                % (c.get("damaged") or 0))
            return True
        except Exception as e:                     # noqa: BLE001
            log("[HEAL] 赛前状态检查异常（暂停进入巅峰）: %r" % (str(e)[:80],))
            return False

    def world_load(self):
        """完整世界数据加载（照官方登录后序列，降低客户端指纹差异）。"""
        if os.environ.get("FLASH_WORLD_LOAD", "1") != "1":
            return
        try:
            tpl = json.load(open(CP.resource("world_load_template.json"),
                                 encoding="utf-8"))
        except Exception:                          # noqa: BLE001
            return
        n = 0
        for item in (tpl.get("frames") or []):
            try:
                _cmd = int(item["cmd"])
                _body = bytes.fromhex(item.get("body_hex") or "")
            except Exception:                      # noqa: BLE001
                continue
            try:
                self._ensure_alive()
                self.send(_cmd, _body)
            except Exception:                      # noqa: BLE001
                break
            n += 1
            time.sleep(random.uniform(0.08, 0.20))
            try:
                self.read_frames(0.05)
            except Exception:                      # noqa: BLE001
                pass
        log("[世界] 世界数据加载完成（%d 帧）" % n)

    def _diagnose_enter_fail(self):
        """45137 被拒原因诊断：返回 (code, 给用户看的说明)。"""
        # 1) 官方客户端是否在运行（顶号风险）
        try:
            _run = CP.official_running()
            _block = [x for x in (_run or [])
                      if str(x).lower() in ("seer.exe", "seerclient.exe")]
            if _block:
                return ("official_client",
                        "检测到官方客户端正在运行（%s）→ 请先关闭官方客户端再开始"
                        "（同时在线会互相顶号）" % ",".join(_block))
        except Exception:                          # noqa: BLE001
            pass
        # Keep the primary bag boundary, even when the reserve bag has enough level-100 pets.
        _issue = _lineup_issue(getattr(self, "pets", None), self.mode)
        if _issue:
            return "lineup", _issue
        # 3) 开放时段
        try:
            _mode = int(getattr(self, "mode", 1) or 1)
            _hour = int(time.localtime().tm_hour)
            if _mode == 2:
                if _hour < 20:
                    return ("time_window",
                            "当前不在 6v6 开放时段（周间 20:00-23:30）→ 已自动停止")
            else:
                if _hour < 11 or _hour >= 23:
                    return ("time_window",
                            "当前不在 3v3 开放时段（11:00-23:00）→ 已自动停止")
        except Exception:                          # noqa: BLE001
            pass
        # 4) 其余：账号限制/禁赛
        return ("restricted",
                "服务器暂时拒绝进入巅峰（45137 空回执，可能为频率/临时风控，不一定封号）→ 已自动停止；"
                "建议等待 30~60 分钟或换客户端确认账号状态，不要连续重试")

    def _validate_entry(self):
        self._accepted_session = None
        self._client_close_reason = None
        self.enter_fail_reason = self.enter_fail_msg = ""
        issue = _lineup_issue(getattr(self, "pets", None), self.mode)
        if not issue:
            return True
        self.enter_fail_reason, self.enter_fail_msg = "lineup", issue
        _rt("lineup_blocked", uid=self.uid, mode=self.mode, before_enter=True)
        log("进场前检查未通过，%s" % issue)
        return False

    def enter_peak_session(self, heal=True):
        """已登录会话直接进巅峰（预热 + 45137），不重连。
        heal=False：跳过赛前回血。"""
        if not self._validate_entry():
            return False
        # v1.2.3：进巅峰前自动回血；v1.3.4 重试时跳过（heal=False）
        if heal:
            log("[HEAL] 进入巅峰前检查回血（pre_heal=%s）"
                % os.environ.get("FLASH_PRE_HEAL", "1"))
            try:
                if not self.pre_battle_heal():
                    self.last_enter_fail = "heal"
                    self.enter_fail_reason = "heal"
                    self.enter_fail_msg = "赛前回血/状态检查未通过（阵亡/未知/背包数据），已停止"
                    log("[HEAL] 赛前状态未通过（阵亡/未知/背包数据），暂停进入巅峰")
                    return False
                self.last_enter_fail = ""
            except Exception as _he:               # noqa: BLE001
                self.last_enter_fail = "heal"
                self.enter_fail_reason = "heal"
                self.enter_fail_msg = "赛前回血/状态检查异常（阵亡/未知/背包数据），已停止"
                log("[HEAL] 赛前状态检查异常，暂停进入巅峰: %r" % (str(_he)[:80],))
                return False
        try:
            with open(CP.resource("replay_template.json"), encoding="utf-8") as fh:
                tpl = json.load(fh)
            for f in tpl["frames"][:8]:
                self.send(int(f["cmd"]), bytes.fromhex(f["body_hex"]))
                time.sleep(0.03)
            time.sleep(0.2)
            self.send(43706)
            self.read_frames(2.0)
            self.peak_preheat()
            for c, b in WARMUP:
                self.send(c, b)
                time.sleep(0.1)
            self.read_frames(1.0)
        except Exception as e:                     # noqa: BLE001
            log("进巅峰预热异常: %r" % (str(e)[:80],))
        t0 = time.time()
        _field_val = int(os.environ.get("PEAK_ENTER_FIELD")
                         or getattr(self, "field", 1) or 1)
        try:
            _n = int(getattr(self, "_peak_attempt_n", 0)) + 1
            self._peak_attempt_n = _n
            _last = float(getattr(self, "_last_peak_attempt_ts", 0) or 0)
            _gap = round(time.time() - _last, 2) if _last else -1
            _rt("enter_peak_attempt", uid=int(getattr(self, "uid", 0) or 0),
                mode=int(getattr(self, "mode", 1) or 1), field=_field_val,
                attempt=_n, gap_s=_gap,
                reject_streak=int(getattr(self, "_peak_reject_streak", 0) or 0),
                cooldown_until=float(getattr(self, "_risk_until", 0) or 0))
            self._last_peak_attempt_ts = time.time()
        except Exception:  # noqa: BLE001
            pass
        self.send(45137, (1).to_bytes(4, "big")
                  + _field_val.to_bytes(4, "big"))
        got = self.wait_for(lambda c, b: c == 45137, 15.0, "45137")
        if got[0] == 45137 and len(got[1]) == 4:
            self.stat_enter = round(time.time() - t0, 2)
            self._peak_reject_streak = 0
            self._accepted_session = self.sess
            self.enter_fail_reason = ""
            _rt("enter_peak_ok", uid=int(getattr(self, "uid", 0) or 0),
                mode=int(getattr(self, "mode", 1) or 1), field=_field_val,
                resp_ms=round((time.time() - t0) * 1000, 1),
                body_hex=got[1].hex())
            log("进巅峰成功（已有会话）→ 45137 回执 %.2fs"
                % (time.time() - t0))
            log("[统计] 进巅峰耗时 %.2fs" % self.stat_enter)
            return True
        if got[0] == 45137:
            _code, _msg = self._diagnose_enter_fail()
            self.enter_fail_reason = _code
            self.enter_fail_msg = _msg
            try:
                self._peak_reject_streak = int(
                    getattr(self, "_peak_reject_streak", 0)) + 1
            except Exception:  # noqa: BLE001
                pass
            _rt("enter_peak_rejected", uid=int(getattr(self, "uid", 0) or 0),
                mode=int(getattr(self, "mode", 1) or 1), field=_field_val,
                resp_ms=round((time.time() - t0) * 1000, 1),
                body_hex=got[1].hex(), code=_code, reason=_msg,
                reject_streak=int(getattr(self, "_peak_reject_streak", 0) or 0),
                attempt=int(getattr(self, "_peak_attempt_n", 0) or 0))
            log("进巅峰被拒（45137 空回执）→ %s" % _msg)
        else:
            self.enter_fail_reason = "timeout"
            self.enter_fail_msg = "进巅峰无回执（45137 超时）→ 网络或服务器繁忙"
            _rt("enter_peak_timeout", uid=int(getattr(self, "uid", 0) or 0),
                mode=int(getattr(self, "mode", 1) or 1), field=_field_val,
                resp_ms=round((time.time() - t0) * 1000, 1))
            log(self.enter_fail_msg)
        return False

    def _enter_peak_fast(self, tries):
        """多服务器扫描：找到"本号主服"（角色数据完整，且 45137 被接受）后进巅峰。"""
        servers = []
        try:
            tok = self.refresh()
            try:
                _gw = C.gateway_handshake(tok, uid=self.uid)
                servers = list(_gw[1]) if _gw and _gw[1] else []
            except Exception as e:               # noqa: BLE001
                log("网关列表获取失败: %r" % (str(e)[:60],))
        except Exception as e:                   # noqa: BLE001
            log("token 刷新失败: %r" % (str(e)[:60],))
        try:
            h, pp = SERVER.rsplit(":", 1)
            servers = list(servers) + [(h, int(pp))]
        except Exception:
            pass
        seen = set()
        cands = []
        for ip, port in servers:
            key = (str(ip), int(port))
            if key not in seen:
                seen.add(key)
                cands.append(key)
        _cache = _load_server_cache()
        _cached = _cache.get(str(self.uid))
        if _cached:
            try:
                _pair = (str(_cached[0]), int(_cached[1]))
                if _pair in cands:
                    cands.remove(_pair)
                cands.insert(0, _pair)
                log("使用缓存主服: %s:%d" % _pair)
            except Exception:
                pass
        try:
            _max_scan = int(os.environ.get("FLASH_SCAN_MAX", "4"))
        except ValueError:
            _max_scan = 4
        if _cached and len(cands) > _max_scan:
            cands = cands[:_max_scan]
        log("服务器扫描: 共 %d 个候选" % len(cands))
        _peak_empty_rej = 0      # 45137 空回执（未开放/禁赛/维护）
        _peak_no_resp = 0        # 45137 无响应（网络/协议）
        _peak_no_data = 0        # 角色数据不完整
        with open(CP.resource("replay_template.json"), encoding="utf-8") as fh:
            tpl = json.load(fh)
        for idx, srv in enumerate(cands):
            if gui_stop_requested():
                return False
            try:
                self.connect(server=srv)
            except Exception as e:               # noqa: BLE001
                log("服务器 %s:%d 登录失败: %r" % (srv[0], srv[1], str(e)[:60]))
                continue
            end, pets = parse_pet_segments(self.sess.init_body)
            self.pets = pets
            self._load_speed_stats(pets)
            if len(pets) < 5:
                _peak_no_data += 1
                log("服务器 %s:%d 数据不完整（pets=%d），跳过" % (srv[0], srv[1], len(pets)))
                try:
                    self.sess.sock.close()
                except OSError:
                    pass
                continue
            if not self._validate_entry():
                return False
            # 完整数据 → 先赛前回血（非 VIP 必需），再进巅峰
            log("[HEAL] 进入巅峰前检查回血（pre_heal=%s）"
                % os.environ.get("FLASH_PRE_HEAL", "1"))
            try:
                if not self.pre_battle_heal():
                    self.last_enter_fail = "heal"
                    self.enter_fail_reason = "heal"
                    self.enter_fail_msg = "赛前回血/状态检查未通过（阵亡/未知/背包数据），已停止"
                    log("[HEAL] 赛前状态未通过（阵亡/未知/背包数据），暂停进入巅峰")
                    return False
                self.last_enter_fail = ""
            except Exception as _he:               # noqa: BLE001
                self.last_enter_fail = "heal"
                self.enter_fail_reason = "heal"
                self.enter_fail_msg = "赛前回血/状态检查异常（阵亡/未知/背包数据），已停止"
                log("[HEAL] 赛前状态检查异常，暂停进入巅峰: %r" % (str(_he)[:80],))
                return False
            for f in tpl["frames"][:8]:
                self.send(int(f["cmd"]), bytes.fromhex(f["body_hex"]))
                time.sleep(0.03)
            time.sleep(0.3)
            self.send(43706)
            self.read_frames(3.0)
            self.peak_preheat()
            for c, b in WARMUP:
                self.send(c, b)
                time.sleep(0.1)
            self.read_frames(1.5)
            t0 = time.time()
            self.send(45137, (1).to_bytes(4, "big")
                      + int(os.environ.get("PEAK_ENTER_FIELD", "1")).to_bytes(4, "big"))
            got = self.wait_for(lambda c, b: c == 45137, 15.0, "45137")
            if got[0] == 45137 and len(got[1]) == 4:
                self.stat_enter = round(time.time() - t0, 2)
                log("快会话 #%d：%s:%d → 45137 回执 %.2fs"
                    % (idx + 1, srv[0], srv[1], time.time() - t0))
                log("[统计] 进巅峰耗时 %.2fs" % self.stat_enter)
                self._accepted_session = self.sess
                self.used_server = srv
                _save_server_cache(self.uid, srv[0], srv[1])
                return True
            if got[0] == 45137:
                _peak_empty_rej += 1
                log("服务器 %s:%d 进巅峰被拒（空回执），停止尝试" % (srv[0], srv[1]))
            else:
                _peak_no_resp += 1
                log("服务器 %s:%d 45137 未收到有效回执，停止本轮" % (srv[0], srv[1]))
            try:
                self.sess.sock.close()
            except OSError:
                pass
            self.sess = None
            if _peak_no_resp:
                self.enter_fail_reason = "timeout"
                self.enter_fail_msg = "45137 未收到有效回执，停止本轮"
                break
            if _peak_empty_rej:
                self.enter_fail_reason, self.enter_fail_msg = self._diagnose_enter_fail()
                if self.enter_fail_reason == "restricted":
                    import risk_guard
                    risk_guard.note_soft(self.uid, "服务器拒绝进入巅峰（45137）", 30)
                log("连续 %d 个服务器 45137 空回执，提前停止扫描（疑似未到开放时段/临时拒绝，不一定封号）"
                    % _peak_empty_rej)
                break
        _tel("error", "peak", "enter_fail", tries=tries,
             empty_rej=_peak_empty_rej, no_resp=_peak_no_resp, no_data=_peak_no_data)
        if _peak_empty_rej and not _peak_no_resp:
            log("所有服务器均无法进入巅峰：45137 空回执 %d 次 → 疑似未到开放时段/维护或临时拒绝（不一定封号）"
                "（请用雷小伊确认禁赛状态）" % _peak_empty_rej)
        elif _peak_no_resp and not _peak_empty_rej:
            log("所有服务器均无法进入巅峰：45137 无响应 %d 次 → 疑似【网络/协议异常】"
                % _peak_no_resp)
        elif _peak_no_data and not (_peak_empty_rej or _peak_no_resp):
            log("所有服务器角色数据均不完整（%d 次）→ 疑似账号在其它客户端在线（顶号）"
                % _peak_no_data)
        else:
            log("所有服务器均无法进入巅峰（空回执 %d / 无响应 %d / 数据不完整 %d）"
                % (_peak_empty_rej, _peak_no_resp, _peak_no_data))
        return False

    def match(self, timeout=None):
        """发 45139 进匹配；返回 (mode, opp_uid) 或 None。"""
        if timeout is None:
            timeout = _match_timeout_for_mode(getattr(self, "mode", 1))
        self._match_rejected = False
        active = getattr(self, "sess", None)
        if active is None or getattr(self, "_accepted_session", None) is not active:
            self.enter_fail_reason = "missing_entry"
            self.enter_fail_msg = "当前连接缺少进场确认，已停止匹配"
            self.requeue_failed = True
            _rt("match_blocked", uid=self.uid, mode=self.mode, reason="missing_entry")
            log(self.enter_fail_msg)
            return None
        self._accepted_session = None  # one successful entry authorizes one match request
        t_match = time.time()
        with _tel_stage("match.search"):
            m = self._match(timeout)
        if m:
            _tel("event", "match", "match_found", mode=m[0], opp_uid=_tel_hex(m[1]),
                 latency_ms=round((time.time() - t_match) * 1000, 1))
        elif not self._match_rejected:
            _tel("error", "match", "match_timeout", timeout_s=timeout)
        return m

    def _match(self, timeout=45.0):
        # 3v3 沿用两条世界查询；6v6 官方不发（实测发了会导致 45139 空回执）
        if self.mode == 1:
            self.send(42399, bytes.fromhex("00000004001a34cb001a34cc001a5903001a53d2"))
            time.sleep(0.08)
            self.send(41206, bytes.fromhex("000000030000002f0000004c0000004d"))
            time.sleep(0.16)
        _t39 = time.time()
        self.send(45139, (1).to_bytes(4, "big") + self.mode.to_bytes(4, "big") + b"\x00" * 4)
        end = time.time() + timeout
        match_mode = 0
        opp = 0
        closed = False
        try:
            _max_resend = int(os.environ.get("FLASH_MATCH_RESEND", "0"))
        except ValueError:
            _max_resend = 0
        _resends = 0
        _last_hb = 0.0
        _next_resend = time.time() + 45.0
        _last_prog = time.time()      # v1.3.14 匹配进度日志
        _hinted66 = False             # v1.3.14 6v6 时段提示只提示一次
        _hinted66_long = False        # v1.9.18 6v6 长等待提示
        while time.time() < end:
            if gui_stop_requested():
                return None
            if (not match_mode and _max_resend > 0 and _resends < _max_resend
                    and time.time() >= _next_resend):
                _resends += 1
                try:
                    self.send(45139, (1).to_bytes(4, "big")
                              + self.mode.to_bytes(4, "big") + b"\x00" * 4)
                except OSError:
                    pass
                log("[卡匹配检测] 45 秒无对手 → 第 %d 次重发 45139（不取消匹配）" % _resends)
                _next_resend = time.time() + 45.0
            # v1.3.14：每 30 秒输出一次匹配进度，避免看起来卡死
            try:
                if time.time() - _last_prog >= 30.0:
                    _last_prog = time.time()
                    _waited = int(time.time() - _t39)
                    log("匹配中… 已等待 %d 秒（%s 模式）"
                        % (_waited, "6v6" if self.mode == 2 else "3v3"))
                    if (not _hinted66 and self.mode == 2
                            and time.localtime().tm_hour < 20):
                        _hinted66 = True
                        log("[提示] 6v6 狂野白天通常不开放（周间 20:00 后），"
                            "建议先用 3v3 模式")
                    if (not _hinted66_long and self.mode == 2
                            and _waited >= 60):
                        _hinted66_long = True
                        log("[提示] 6v6 已 60 秒无对手：可能队列无人或账号匹配限流；"
                            "90 秒仍未匹配将停止重试")
            except Exception:              # noqa: BLE001
                pass
            # 排队期间只发心跳（官方行为）；不再连发 46046 世界查询
            _now_hb = time.time()
            if _now_hb - _last_hb >= 1.5:
                try:
                    self.send(1002)
                except OSError:
                    pass
                _last_hb = _now_hb
            frames, closed = self.read_frames(0.60)
            if os.environ.get("FLASH_DEBUG_MATCH") == "1":
                for _c, _b in frames:
                    log("  [调试] 收到 %d 长度=%d %s" % (_c, len(_b), _b.hex()[:120]))
            for _idx, (c, b) in enumerate(frames):
                if c == 45141 and len(b) >= 8:
                    match_mode = B.u32(b, 0)
                    opp = B.u32(b, 4)
                    self.pending.extend(frames[_idx + 1:])
                    break
                if c == 45139 and len(b) == 0:
                    self.match_refusal_context = _match_refusal_context(self.mode)
                    log("  ✗ 匹配被拒（45139 空回执），具体原因未确认，立即停止")
                    _tel("error", "match", "rejected")
                    _rt("match_rejected_45139", entry_confirmed=True, context=self.match_refusal_context,
                        uid=int(getattr(self, "uid", 0) or 0),
                        mode=int(getattr(self, "mode", 1) or 1),
                        resp_ms=round((_t39 and (time.time() - _t39) * 1000) or 0, 1),
                        body_hex=b.hex())
                    self._match_rejected = True
                    return None
                if c == 45139 and len(b) == 4 and B.u32(b, 0) >= 0x01000000:
                    match_mode = self.mode
                    opp = B.u32(b, 0)
                    log("  ★ 45139 回执含对手 uid=%08X" % opp)
                    self.pending.extend(frames[_idx + 1:])
                    break
                if c == 45143:
                    self.pending.append((c, b))
            if match_mode or closed:
                break
        if closed:
            _tel("error", "match", "disconnect", timeout_s=timeout)
        if not match_mode or not opp:
            _rt("match_timeout", uid=int(getattr(self, "uid", 0) or 0),
                mode=int(getattr(self, "mode", 1) or 1),
                wait_s=round(time.time() - _t39, 1))
            log("匹配超时（无有效对手信息）")
            return None
        self.stat_match = round(time.time() - _t39, 2)
        _rt("match_found", uid=int(getattr(self, "uid", 0) or 0),
            mode=int(getattr(self, "mode", 1) or 1), opp="%08X" % opp,
            latency_ms=round((time.time() - _t39) * 1000, 1))
        log("★ 匹配成功 mode=%d opp=%08X" % (match_mode, opp))
        log("[统计] 匹配耗时 %.2fs" % self.stat_match)
        return (match_mode, opp)

    def pet_name_by_ct(self, catch_time):
        """按 catchTime 查精灵中文名（查不到返回“未知精灵”，不显示编号）。"""
        try:
            ct = int(catch_time or 0)
            sp = 0
            for _p in (getattr(self, "pets", None) or []):
                if int(_p.get("catchTime") or 0) == ct:
                    sp = int(_p.get("id") or 0)
                    break
            if not sp:
                sp = int(((getattr(self, "_pet_by_ct", {}) or {})
                          .get(ct) or {}).get("id") or 0)
            if sp:
                try:
                    nm = ((self.policy.monsters or {}).get(sp) or {}).get("name") or ""
                except Exception:          # noqa: BLE001
                    nm = ""
                if nm:
                    return nm
                return "未知精灵"
        except Exception:                  # noqa: BLE001
            pass
        return "未知精灵"

    def skill_name(self, skill_id):
        """技能中文名（查不到返回 未知技能；0=未出招）。"""
        try:
            sid = int(skill_id or 0)
            if not sid:
                return "未出招"
            mv = (getattr(self, "policy", None).moves or {}).get(sid) or {}
            return mv.get("name") or "未知技能"
        except Exception:                  # noqa: BLE001
            return "未知技能"

    def species_name(self, species_id):
        """种族中文名（查不到返回 未知精灵）。"""
        try:
            sp = int(species_id or 0)
            if not sp:
                return "未知精灵"
            mon = (getattr(self, "policy", None).monsters or {}).get(sp) or {}
            return mon.get("name") or "未知精灵"
        except Exception:                  # noqa: BLE001
            return "未知精灵"

    def opp_name_by_ct(self, catch_time):
        """对手 catchTime -> 中文名。"""
        try:
            ct = int(catch_time or 0)
            sp = int((getattr(self, "opp_species", {}) or {}).get(ct) or 0)
            if sp:
                return self.species_name(sp)
        except Exception:                  # noqa: BLE001
            pass
        return "未知精灵"

    def _load_speed_stats(self, pets):
        """解析我方宠物真实速度（AI 速度线基础）。"""
        try:
            import speed_data as _SD
            st = _SD.parse_my_stats(getattr(self.sess, "init_body", b""), pets)
            self._pet_stats = st
            self._pet_speed = {int(ct): int(v.get("speed") or 0)
                               for ct, v in st.items()}
            _txt = []
            for _p in (pets or [])[:12]:
                _ct = int(_p.get("catchTime") or 0)
                _sp = int(_p.get("id") or 0)
                _txt.append("%s=%d" % (_SD.species_name(_sp) or ("%04X" % _sp),
                                       self._pet_speed.get(_ct) or 0))
            if _txt and os.environ.get("FLASH_SPEED_DEBUG") == "1":
                log("[速度线] 我方宠物速度：%s" % "、".join(_txt))
        except Exception:                  # noqa: BLE001
            self._pet_stats = {}
            self._pet_speed = {}

    def _ensure_alive(self):
        """发送前确认 socket 仍可用；已断开抛 RuntimeError（daemon 会友好处理）。"""
        sock = getattr(getattr(self, "sess", None), "sock", None)
        try:
            if sock is None or sock.fileno() < 0:
                raise RuntimeError("session closed")
        except RuntimeError:
            raise
        except Exception as _e:                # noqa: BLE001
            raise RuntimeError("session closed: %r" % (str(_e)[:60],))

    def requeue(self, timeout=None):
        """只进一次巅峰；失败交由守护进程停止本轮。"""
        if timeout is None:
            timeout = _match_timeout_for_mode(getattr(self, "mode", 1))
        self.pending = []
        self.enter_fail_reason = ""
        self.requeue_failed = False
        self.requeue_fail_reason = ""
        ok = False
        try:
            self.field = int(os.environ.get("PEAK_ENTER_FIELD", "1") or 1)
            ok = bool(self.enter_peak_session(heal=True))
        except Exception as exc:
            log("再次进巅峰异常，停止自动重试：%s" % type(exc).__name__)
        if not ok:
            self.requeue_failed = True
            self.requeue_fail_reason = getattr(self, "last_enter_fail", "") or ""
            return None
        log("再次进巅峰 OK → 匹配")
        return self.match(timeout)

    def bp(self, mode, opp):
        with _tel_stage("bp.bp"):
            result = self._bp(mode, opp)
            _rt("bp_stages", uid=self.uid, ok=bool(result), **self._bp_info)
            return result

    def _bp(self, mode, opp):
        _started_bp = self._bp_start = time.monotonic()
        _meta = self._bp_info = FM.draft_record(mode)
        # v1.9.8: 阵亡/0HP/未知宠不参与出战选择；数量不足时在提交前安全失败。
        _unavail = {int(x) for x in (getattr(self, "_unavailable_pets", set()) or set()) if x}
        _pool = [p for p in (getattr(self, "pets", None) or [])
                 if int(p.get("catchTime") or 0) not in _unavail]
        if _unavail:
            log("[BP] 排除阵亡/0HP/未知宠 %d 只：%s；可选 %d 只"
                % (len(_unavail),
                   ",".join(self.pet_name_by_ct(x) for x in sorted(_unavail)), len(_pool)))
        self._bp_no_cancel = False
        self._bp_stage3_sent = None
        self._bp_opponents = []
        self._bp_all_opponents = []
        self.opp_species = {}
        self.opp_style = ""
        self.core_pet = 0
        self.battle_team = []
        self._bp_early = False
        def _first_load(cmd):
            if cmd in (2401, 2502, 2503, 2504) and "load_ms" not in _meta:
                _meta["load_ms"] = round((time.monotonic() - _started_bp) * 1000)
                if self._bp_stage3_sent is not None:
                    _meta["stage3_to_load_ms"] = round((time.monotonic() - self._bp_stage3_sent) * 1000)

        # 真实抓包：40002 正文 = [我方uid][对手uid]
        self.send(40002, self.uid.to_bytes(4, "big") + opp.to_bytes(4, "big"))
        time.sleep(0.05)
        self.send(2051, opp.to_bytes(4, "big"))
        time.sleep(0.05)
        self.send(41635, opp.to_bytes(4, "big"))
        opp_pets = []
        bans = []
        banned = []
        _seen_45143 = False
        if mode not in (1, 2) or mode != self.mode:
            log("BP 模式不一致，停止提交")
            return False
        queued, self.pending = self.pending, []
        deadline = time.monotonic() + _bp_roster_timeout(mode)
        _roster_retry_i = 0
        _roster_resends = 0
        _seen_cmds = set()
        while True:
            _cancel = getattr(self, "_bp_stop_requested", None)
            if _cancel and _cancel():
                _meta["stop"] = "user_stop"
                return False
            if time.monotonic() >= deadline:
                if mode == 2 and opp_pets and not _seen_45143 and not _meta["waited_for_server"]:
                    # Wait only for this specific incomplete draft. No extra submission
                    # or match cancellation while the server may start loading.
                    _meta["waited_for_server"] = True
                    deadline = _started_bp + 90  # historical loading delays reached 76 seconds
                    log("BP 已收到对手名单，未收到 45143，等待开战配置或迟到的禁选通知")
                    if time.monotonic() >= deadline:
                        break
                else:
                    break
            # v1.9.19: re-ask for opponent roster if 41635 was lost / slow.
            try:
                _bp_el = time.monotonic() - _started_bp
                while (int(mode or 0) == 2 and not opp_pets
                       and _roster_retry_i < len(BP_ROSTER_RETRY_AT)
                       and _bp_el >= BP_ROSTER_RETRY_AT[_roster_retry_i]):
                    _rt_at = BP_ROSTER_RETRY_AT[_roster_retry_i]
                    _roster_retry_i += 1
                    _roster_resends += 1
                    try:
                        self.send(41635, opp.to_bytes(4, "big"))
                        log("BP 未收到对手名单（%.0f 秒）→ 第 %d 次重发 41635 查询"
                            % (_bp_el, _roster_resends))
                    except OSError:
                        pass
            except Exception:              # noqa: BLE001
                pass
            if queued:
                frames, queued, closed = queued, [], False
            else:
                frames, closed = self.read_frames(0.4)
            for c, b in frames:
                try:
                    _seen_cmds.add(int(c))
                except Exception:          # noqa: BLE001
                    pass
                if c == 45139 and not b:
                    self._bp_no_cancel = self._match_rejected = True
                    _meta["stop"] = "match_rejected_45139"
                    return False
                if c in (2401, 2502, 2503, 2504, 2505, 2506):
                    _first_load(c)
                    self.pending.append((c, b))
                if c == 41635 and not opp_pets:
                    _dump_frame("S2C_41635", b)
                    opp_pets = parse_opp_pets_ex(b) or B.BattleBot.parse_opp_pets(b)
                    _meta["roster_loaded"] = bool(opp_pets)
                    self._bp_opponents = list(opp_pets)
                    self._bp_all_opponents = list(opp_pets)
                    self.opp_species = {p["catchTime"]: p.get("species") or 0 for p in opp_pets}
                    log("对手宠物 %d: %s" % (len(opp_pets),
                                             [self.species_name(p.get("species") or 0)
                                              for p in opp_pets[:6]]))
                    _tel("event", "bp", "opp_pets", n=len(opp_pets),
                         pets=[_tel_hex(p["catchTime"]) for p in opp_pets[:6]])
                if c == 45143:
                    vals = [B.u32(b, i) for i in range(0, len(b) - 3, 4)]
                    if len(b) not in (12, 16) or vals[0] != mode:
                        log("BP 忽略模式或长度异常的 45143")
                        continue
                    banned = [v for v in vals[1:] if 0x40000000 <= v <= 0x7FFFFFFF]
                    _seen_45143 = True
                    _meta["missing_45143"] = False
                    _meta["ban_ms"] = round((time.monotonic() - _started_bp) * 1000)
                    log("45143 对手禁我方: %s" % [self.pet_name_by_ct(v) for v in banned])
                    _tel("event", "bp", "opp_bans", via="live",
                         banned=[_tel_hex(v) for v in banned])
            if closed:
                self._bp_no_cancel = True
                _meta["stop"] = "disconnected"
                log("BP 阶段断线")
                _tel("error", "bp", "disconnect", opp=_tel_hex(opp))
                return False
            if any(cmd in (2503, 2504, 2506) for cmd, _ in self.pending):
                self._bp_early = True
                _meta["early_load"] = True
                log("BP 已进入加载或结算，保留后续帧")
                self.battle_team = []
                self._bp_stage3_sent = None
                self._bp_last_stage_ts = time.time()
                return True
            if opp_pets and _seen_45143:
                break
        if not opp_pets or not _seen_45143:
            self._bp_no_cancel = bool(_meta["waited_for_server"])
            _meta["stop"] = "missing_bans" if opp_pets else "missing_roster"
            _meta["wait_ms"] = round((time.monotonic() - _started_bp) * 1000)
            if opp_pets:
                log("BP 超时：已收到对手名单，但 %.0f 秒内未收到 45143/开战配置"
                    " → 判定对手未禁选或服务器未开战（非我方 BP 提交失败）"
                    % (_meta["wait_ms"] / 1000.0))
            else:
                _seen_txt = ",".join(str(x) for x in sorted(_seen_cmds)) or "无"
                _meta["seen_cmds"] = sorted(_seen_cmds)
                _meta["roster_resends"] = _roster_resends
                log("BP 缺少对手名单（%.0f 秒内未收到 41635 对手资料；"
                    "已见帧=%s；已重发 41635=%d 次），停止提交"
                    % ((time.monotonic() - _started_bp), _seen_txt,
                       _roster_resends))
            _tel("error", "bp", "timeout", opp_pets=len(opp_pets), banned=len(banned))
            return False
        bans_n = 2 if mode == 1 else 3  # 3v3 禁 2 只，6v6 禁 3 只（真实抓包实测）
        _opp_attrs = []
        try:
            _opp_attrs = [self.policy.attr_of(p.get("species") or 0) for p in opp_pets]
        except Exception:
            _opp_attrs = []
        # 我方阵容属性用于评估“对手威胁”（先按强度取前 N）
        _pre_picks = []
        try:
            _pre_picks = self.policy.select_team(_pool, _opp_attrs, 6,
                                                 exclude=banned)
        except Exception:
            _pre_picks = []
        _pre_by_ct = {p.get("catchTime"): p for p in self.pets}
        _our_attrs = []
        for _ct in _pre_picks:
            _p = _pre_by_ct.get(_ct)
            if _p:
                _our_attrs.append(self.policy.attr_of(_p.get("id") or 0))
        # 仅在 45143 尚未下发对手真实禁选（banned 为空）时预测对手禁我方；
        # 已收到 45143 真实 banned 后，对手不会再禁我方，不得对未被禁的主力施加 -260 避让惩罚
        _pred_bans = []
        try:
            if (not banned) and self.policy and opp_pets and _pool:
                _opp_attrs_all = [self.policy.attr_of_pet(q) for q in opp_pets]
                _threats_pre = []
                for _p in _pool:
                    _pa = self.policy.attr_of(_p.get("id") or 0)
                    _t = sum(self.policy.factor(_pa, oa) for oa in _opp_attrs_all) / max(1, len(_opp_attrs_all))
                    _threats_pre.append((_t * self.policy.pet_score(_p) * 0.02, _p["catchTime"]))
                _threats_pre.sort(reverse=True)
                _pred_bans = [ct for _s, ct in _threats_pre[:2]]
                if _pred_bans:
                    log("预测对手禁我方: %s" % [self.pet_name_by_ct(x) for x in _pred_bans])
        except Exception:                  # noqa: BLE001
            _pred_bans = []
        try:
            if os.environ.get("FLASH_BP_V2", "1") != "0":
                _pre_team_pets = []
                for _ct in _pre_picks:
                    _pp = _pre_by_ct.get(_ct)
                    if _pp:
                        _pre_team_pets.append(_pp)
                if not _pre_team_pets:
                    _pre_team_pets = list(_pool[:6])
                try:
                    _avail = [p for p in _pool if p["catchTime"] not in set(banned)]
                    _core_av = max(_avail, key=lambda p: self.policy.pet_score(p)) \
                        if _avail else None
                except Exception:                  # noqa: BLE001
                    _core_av = None
                if os.environ.get("FLASH_BP_SEARCH", "1") == "1":
                    try:
                        bans = self.policy.select_bans_search(
                            opp_pets, _pool, bans_n, need=3 if self.mode == 1 else 6,
                            exclude=banned, avoid=_pred_bans)
                    except TypeError:
                        bans = self.policy.select_bans_search(
                            opp_pets, _pool, bans_n, need=3 if self.mode == 1 else 6,
                            exclude=banned)
                if not bans:
                    bans = self.policy.select_bans_v2(
                        opp_pets, _pre_team_pets, bans_n,
                        protect_pets=[_core_av] if _core_av else None)
            else:
                bans = self.policy.select_bans(opp_pets, _our_attrs, bans_n)
        except Exception:
            bans = []
        if not bans:
            bans = [p["catchTime"] for p in opp_pets[:bans_n]]
        while len(bans) < bans_n:
            bans.append(0)
        # 禁宠后的对手阵容属性（选人时不再针对被禁宠）
        _opp_attrs_after = []
        try:
            _bct = set(bans)
            _opp_attrs_after = [self.policy.attr_of(p.get("species") or 0)
                                for p in opp_pets if p.get("catchTime") not in _bct]
        except Exception:
            _opp_attrs_after = list(_opp_attrs)
        if not _opp_attrs_after:
            _opp_attrs_after = list(_opp_attrs)
        # 我方选宠：按等级从高到低选 3 只（排除对手禁用的）
        _pol = self.policy

        def _score(p):
            if _pol:
                try:
                    return _pol.pet_score(p)
                except Exception:
                    return 0
            try:
                return int(p.get("level") or 0)
            except Exception:
                return 0
        _need = 6 if self.mode == 2 else 3
        # 用对手属性做“克制+抗性”选人
        try:
            if os.environ.get("FLASH_BP_V2", "1") != "0":
                _banned_set = {b for b in bans if b}
                _opp_after_pets = [q for q in opp_pets
                                   if q.get("catchTime") not in _banned_set]
                try:
                    _style, _counts = self.policy.opp_style(_opp_after_pets or opp_pets)
                    self.opp_style = _style
                    log("对手风格: %s %s" % (_style, _counts))
                except Exception:                  # noqa: BLE001
                    self.opp_style = ""
                picks = list(self.policy.select_team_v2(
                    _pool, _opp_after_pets, _need, exclude=banned,
                    style=getattr(self, "opp_style", ""), avoid=_pred_bans))
            else:
                picks = list(self.policy.select_team(_pool, _opp_attrs_after, _need,
                                                    exclude=banned))
        except Exception:
            picks = []
        if len(picks) < _need:
            ordered = sorted(_pool, key=_score, reverse=True)
            for p in ordered:
                ct = p["catchTime"]
                if ct in banned or ct in picks:
                    continue
                picks.append(ct)
                if len(picks) >= _need:
                    break
        # v1.0.62：脚本包 BP.ini 优先（禁用 / 首发 / 出战）
        try:
            _spkg_bp = getattr(self, "_script_pkg", None)
            if _spkg_bp is not None:
                _sp2ct = {}
                for _p in _pool:
                    try:
                        if _p["catchTime"] not in banned:
                            _sp2ct.setdefault(int(_p.get("id") or 0), _p["catchTime"])
                    except Exception:              # noqa: BLE001
                        pass
                _opp_by_sp = {}
                for _q in opp_pets:
                    try:
                        _opp_by_sp.setdefault(
                            int(_q.get("species") or 0), []).append(_q["catchTime"])
                    except Exception:              # noqa: BLE001
                        pass
                _want_bans = []
                for _sp in (_spkg_bp.bans or []):
                    for _ctq in _opp_by_sp.get(int(_sp), []):
                        if _ctq not in _want_bans:
                            _want_bans.append(_ctq)
                            break
                    if len(_want_bans) >= bans_n:
                        break
                if _want_bans:
                    for _b0 in bans:
                        if len(_want_bans) >= bans_n:
                            break
                        if _b0 and _b0 not in _want_bans:
                            _want_bans.append(_b0)
                    bans = _want_bans[:bans_n]
                    log("BP脚本禁用: %s" % [self.opp_name_by_ct(x) for x in bans])
                # v1.0.63：匹配 BP.ini 条件段（对手禁我方组合）
                _lineup_bp = list(_spkg_bp.lineup or [])
                _first_bp = list(_spkg_bp.first or [])
                try:
                    _banned_sp = set()
                    _bct_set = {b for b in banned if b}
                    for _p in _pool:
                        if _p["catchTime"] in _bct_set:
                            _banned_sp.add(int(_p.get("id") or 0))
                    _cond = _spkg_bp.match_condition(_banned_sp)
                    if _cond:
                        if _cond.get("lineup"):
                            _lineup_bp = list(_cond["lineup"])
                        if _cond.get("first"):
                            _first_bp = list(_cond["first"])
                        log("BP脚本条件段命中: %s"
                            % "/".join(str(x) for x in sorted(_banned_sp)))
                except Exception:              # noqa: BLE001
                    pass
                if _lineup_bp or _first_bp:
                    _banned2 = set(banned)
                    _want_picks = []
                    for _sp in list(_lineup_bp) + list(_first_bp):
                        _ctw = _sp2ct.get(int(_sp))
                        if (_ctw and _ctw not in _banned2
                                and _ctw not in _want_picks):
                            _want_picks.append(_ctw)
                    if _want_picks:
                        for _ctw in picks:
                            if len(_want_picks) >= _need:
                                break
                            if _ctw not in _banned2 and _ctw not in _want_picks:
                                _want_picks.append(_ctw)
                        picks = _want_picks[:_need]
                        for _sp in (_first_bp or []):
                            _ctl = _sp2ct.get(int(_sp))
                            if _ctl and _ctl in picks:
                                picks = [_ctl] + [c for c in picks if c != _ctl]
                                break
                        log("BP脚本阵容: %s（首发 %s）"
                            % ([self.pet_name_by_ct(x) for x in picks],
                               self.pet_name_by_ct(picks[0]) if picks else "?"))
        except Exception as _bpe:                  # noqa: BLE001
            log("BP脚本应用失败（忽略）: %r" % (str(_bpe)[:80],))

        # 保留核心宠：评分最高的宠放最后出场（首发用非核心）
        try:
            _by_ct = {p["catchTime"]: p for p in self.pets}
            _ordered = sorted(picks, key=lambda ct: _score(_by_ct.get(ct) or {}))
            _safe = [ct for ct in _ordered if ct not in set(locals().get("_pred_bans", []))]
            self.core_pet = (_safe[-1] if _safe else _ordered[-1]) if _ordered else 0
            try:
                _bset_core = {b for b in bans if b}
                _opp_core = [q for q in opp_pets if q.get("catchTime") not in _bset_core] or opp_pets
                _counter = self.policy.counter_core(
                    [_by_ct[ct] for ct in picks if ct in _by_ct], _opp_core)
                if _counter and _counter in picks:
                    self.core_pet = _counter
            except Exception:                  # noqa: BLE001
                pass
            if len(_ordered) > 1 and self.core_pet:
                picks = [ct for ct in _ordered if ct != self.core_pet] + [self.core_pet]
            if self.core_pet:
                log("核心宠: %s（压轴出场）" % self.pet_name_by_ct(self.core_pet))
        except Exception:
            self.core_pet = 0
        # 策略 v2：minimax 首发（对抗对手阵容的最坏情况最优 + 速度/控场/核心保留）
        try:
            if os.environ.get("FLASH_BP_V2", "1") != "0" and len(picks) > 1:
                _by_ct3 = {p["catchTime"]: p for p in self.pets}
                _sel_pets = [_by_ct3[ct] for ct in picks if ct in _by_ct3]
                _banned_set2 = {b for b in bans if b}
                _opp_sel = [q for q in opp_pets
                            if q.get("catchTime") not in _banned_set2]
                if mode == 1:
                    _primary = _bp_primary(self.pets)
                    _sel_pets = [p for p in _sel_pets if p["catchTime"] in _primary]
                # 保留压轴核心：有其它可选首发时不将 core_pet 推上盲猜首发送控
                _lead_pool = ([p for p in _sel_pets if p.get("catchTime") != self.core_pet]
                              if (self.core_pet and len(_sel_pets) > 1) else _sel_pets)
                _lead = 0
                if _lead_pool:
                    try:
                        _lead = self.policy.minimax_lead(
                            _lead_pool, _opp_sel, core_ct=self.core_pet,
                            speeds=getattr(self, "_pet_speed", None))
                    except TypeError:
                        _lead = self.policy.minimax_lead(_lead_pool, _opp_sel)
                if _lead and _lead in picks:
                    _rest = [c for c in picks if c != _lead]
                    if self.core_pet and self.core_pet in _rest:
                        _rest = [c for c in _rest if c != self.core_pet] + [self.core_pet]
                    picks = [_lead] + _rest
                    log("首发(策略): %s" % self.pet_name_by_ct(_lead))
        except Exception:
            pass
        self.battle_team = picks[:]
        try:
            self.opp_species = {p["catchTime"]: (p.get("species") or 0)
                                for p in opp_pets}
        except Exception:
            self.opp_species = {}
        # 本地阵容预设（GUI"一键换背包"）：FLASH_LINEUP=hex,hex,...
        try:
            _lp_env = os.environ.get("FLASH_LINEUP", "").strip()
            if _lp_env:
                _mask = {p["catchTime"] for p in self.pets}
                _want = []
                for _tok in _lp_env.replace(";", ",").split(","):
                    _tok = _tok.strip()
                    if not _tok:
                        continue
                    try:
                        _ct = int(_tok, 16)
                    except ValueError:
                        continue
                    if _ct in _mask and _ct not in banned and _ct not in _want:
                        _want.append(_ct)
                if _want:
                    _fill = [ct for ct in picks if ct not in _want]
                    _want = (_want + _fill)[:_need]
                    picks = _want
                    self.battle_team = picks[:]
                    log("已应用阵容预设(%d 只): %s"
                        % (len(picks), [self.pet_name_by_ct(x) for x in picks]))
        except Exception as _e:  # noqa: BLE001
            log("阵容预设应用失败（忽略）: %r" % (str(_e)[:60],))
        try:
            final, targets = _bp_finalize(mode, self.pets, opp_pets, banned, picks, bans, _score, unavailable=_unavail)
        except ValueError as exc:
            _meta["stop"] = "invalid_roster"
            log("BP 校验失败：%s" % exc)
            return False
        if final != picks or targets != bans:
            log("BP 校正：原首发=%s 新首发=%s 有效禁位=%d"
                % (self.pet_name_by_ct(picks[0]) if picks else "未知精灵",
                   self.pet_name_by_ct(final[0]), len(targets)))
        picks, bans = final, targets
        self.battle_team = picks[:]
        self._bp_opponents = [p for p in opp_pets if p.get("catchTime") not in set(bans)]
        _meta["picks"] = FM.positions(picks, self.pets)
        _meta["pick0_pos"] = _meta["picks"][0]
        if self.core_pet not in picks:
            self.core_pet = 0
        _tel("decision",
             {"mode": mode, "opp": _tel_hex(opp),
              "opp_pets": len(opp_pets), "my_pets": len(self.pets)},
             {"bans": [_tel_hex(x) for x in bans],
              "picks": [_tel_hex(x) for x in picks]},
             "bp_v1")
        try:
            if _opp_attrs:
                log("对手属性: %s" % ", ".join(a or "?" for a in _opp_attrs))
        except Exception:
            pass
        log("BP: 禁 %s / 选 %s" % ([self.opp_name_by_ct(x) for x in bans],
                                   [self.pet_name_by_ct(x) for x in picks]))
        _rest = picks[1:6]
        _bp_type = self.mode   # 45144 [stage][mode]：3v3=1，6v6=2（真实抓包）
        stages = [
            B.pad8(1, _bp_type, opp, *bans),
            B.pad8(2, _bp_type, opp, picks[0]),
            B.pad8(3, _bp_type, opp, *_rest),
        ]
        self._bp_last_stage_ts = time.time()
        _bp_acks = 0
        _bp_uncertain = False
        self._bp_stage3_sent = None
        for idx, body in enumerate(stages):
            if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                try:
                    log("  [BP] 发送 45144 阶段%d 长度=%d" % (idx + 1, len(body)))
                except Exception:
                    pass
            try:
                _dump_frame("C2S_45144", body)
                _sent = time.monotonic()
                self.send(45144, body)
                if idx == 2:
                    self._bp_stage3_sent = _sent
                    _meta["submitted"] = True
                    _meta["stage3_ms"] = round((_sent - _started_bp) * 1000)
                    self._bp_last_stage_ts = time.time()
            except OSError:
                _meta["stop"] = "send_error"
                log("BP stage%d 发送失败" % (idx + 1))
                return False
            _end = _sent + 6.0
            _extra = 0
            _acked = False
            while time.monotonic() < _end:
                _frames, _closed = self.read_frames(0.4)
                for _c, _b in _frames:
                    if _c == 45139 and not _b:
                        self._bp_no_cancel = self._match_rejected = True
                        _meta["stop"] = "match_rejected_45139"
                        return False
                    if _c != 45144:
                        _first_load(_c)
                        self.pending.append((_c, _b))
                    elif _b or _acked:
                        _extra += 1
                        _bp_uncertain = True
                        log("BP stage%d 非空或重复回执 len=%d" % (idx + 1, len(_b)))
                    else:
                        _acked = True
                if _closed:
                    self._bp_no_cancel = True
                    _meta["stop"] = "disconnected"
                    log("BP stage%d 连接关闭" % (idx + 1))
                    return False
                if _acked or any(c in (2503, 2504, 2506) for c, _ in _frames):
                    break
            if _acked:
                _bp_acks += 1
            else:
                _bp_uncertain = True
            _meta["uncertain"] = _bp_uncertain
            _meta["stages"].append(dict(stage=idx+1, empty_ack=_acked,
                wait_ms=round((time.monotonic()-_sent)*1000), other_acks=_extra,
                uncertain=_bp_uncertain))
            log("  BP stage%d 已发%s 等待=%dms%s" % (
                idx + 1, "（空回执）" if _acked else "（无回执）",
                round((time.monotonic() - _sent) * 1000),
                " 回执归属不确定" if _bp_uncertain else ""))
            if any(c in (2503, 2504, 2506) for c, _ in self.pending):
                break
            time.sleep(1.2)
        _tel("event", "bp", "stages_sent", n=idx + 1, empty_acks=_bp_acks,
             uncertain=_bp_uncertain)
        if any(c in (2503, 2504, 2506) for c, _ in self.pending):
            _meta["early_load"] = self._bp_early = not _meta["submitted"]
            return True
        # 加载前的心跳组（capture_action 15:23:54 实测）
        self.send(46046, bytes.fromhex("0000000100000ceb"))
        time.sleep(0.2)
        self.send(46046, bytes.fromhex("0000000100000ced"))
        time.sleep(0.2)
        self.send(41228, int(time.time()).to_bytes(4, "big"))
        time.sleep(0.1)
        self.send(2192)
        time.sleep(0.1)
        self.send(46046, bytes.fromhex("000000010001a7f0"))
        time.sleep(0.2)
        self.send(4475, bytes.fromhex("00061ae500061d0a00000002"))
        self.send(4047)
        self.send(41080, bytes.fromhex("00000ff6"))
        self.send(2707, bytes.fromhex("00004e2c"))
        self.send(9134)
        time.sleep(0.3)
        self.send(4475, bytes.fromhex("0016e3600016e74700000002"))
        return True

    def battle(self, opp, max_seconds=240.0):
        with _tel_stage("battle.battle"):
            ok = self._battle(opp, max_seconds)
            if not ok:
                summary = getattr(self, "_bp_summary", {}) or {}
                _rt("bp_result", uid=self.uid, mode=self.mode, battle_id=summary.get("battle_id"),
                    verified=bool(summary.get("verified")), fallback=summary.get("fallback"),
                    classification=summary.get("classification"), completed=False, won=None)
            return ok

    def _battle(self, opp, max_seconds):
        opp = opp or 0
        self.need_surrender = False
        self.stat_reason = None
        _actions = ServerActions()
        _health = CombatHealth(os.environ)
        _watch = SettlementWatch(self.mode, lambda kind, **data: _rt(kind, uid=self.uid, **data))
        _expected = 6 if self.mode == 2 else 3
        _chosen = list(getattr(self, "battle_team", None) or [])
        _bp = dict(getattr(self, "_bp_info", {}) or {})
        if not _bp:
            _bp = FM.draft_record(self.mode)
            _bp.update(submitted=len(_chosen) == _expected, missing_45143=None,
                       picks=FM.positions(_chosen, self.pets))
            _bp["pick0_pos"] = _bp["picks"][0] if _chosen else None
        _watch.battle_id = _bp["battle_id"]
        _bp.update(verified=False, classification="unverified", fallback=None)
        self._bp_summary = _bp
        self._bp_preferred_lead = 0
        _opponents = list(getattr(self, "_bp_opponents", None) or [])
        _checked_2505 = False
        # v1.9.8: 上局残留的 2505/2506 等帧不得带入本局，否则会把上局阵亡当成本局状态。
        try:
            _stale_cmds = {2505, 2506, 2405, 2407, 2394, 2404}
            _stale_n = sum(1 for _c, _b in (self.pending or [])
                           if _c in _stale_cmds)
            if _stale_n:
                self.pending = [(_c, _b) for _c, _b in (self.pending or [])
                                if _c not in _stale_cmds]
                log("[战斗] 清理上局残留帧 %d（2505/2506/240x）" % _stale_n)
        except Exception:                      # noqa: BLE001
            pass
        # v1.5.0 AI 决策遥测（每局结束由 daemon 写入 ai_events.jsonl 上传）
        try:
            self._telem = {
                "battle_id": _watch.battle_id, "settlement": _watch.stats,
                "health": _health.stats, "actions": _actions.stats, "bp": _bp,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "version": str(getattr(CP, "VERSION", "?")),
                "uid": int(getattr(self, "uid", 0) or 0),
                "mode": int(getattr(self, "mode", 1) or 1),
                "speed": {"faster": 0, "slower": 0, "unknown": 0},
                "switch_eval": 0, "switch_signal": 0, "switch_applied": 0,
                "skill_rounds": 0, "anomaly": [], "risk": [],
                "_edge_turns": [],
            }
        except Exception:                  # noqa: BLE001
            self._telem = None
        try:
            _ai_thr = float(os.environ.get("FLASH_AI_SWITCH_VALUE", "18") or 18)
        except (TypeError, ValueError):
            _ai_thr = 18.0
        _ai_on = _ai_thr > 0
        try:
            if self._telem is not None:
                self._telem["ai_thr"] = _ai_thr
        except Exception:                  # noqa: BLE001
            pass
        load_sent = False
        ready0a = False
        started = False
        turn = 0
        t0 = time.time()
        fsm = BattleFSM(self.uid)
        next_action = 0.0          # 下一次出招时间
        switch_sent = False
        switch_target = 0
        awaiting = False           # 已发 2405，等待 2505 回执
        action_ts = 0.0           # 最近一次出招时间（回执超时保护）
        switch_fallback_done = False  # 无回执时是否已尝试过换宠兜底
        used_util = set()             # 本局已用过的属性技能 (ct, sid)
        last_action = 0.0
        switch_idx = 0
        last_switch_t = 0.0        # 上一次 2407 时间（节流）
        switch_attempts = 0        # must_switch 连续换宠次数
        switch_pending = False     # 已发 2407，等待服务器确认
        _rescue_last = 0.0         # v1.3.7 换宠不同步救援节流
        _sur_sent = False          # v1.3.7 是否已发过主动认输
        _cap_logged = False        # v1.3.7 是否已提示超时认输
        _fb_switch_tries = 0       # v1.3.0 换宠无目标时强制换宠次数
        _fb_last_ts = 0.0          # v1.3.0 兜底动作节流时间
        switch_deadline = 0.0
        switch_tried = set()       # 已尝试过的换宠目标
        surrendered = False        # 是否已按回合上限认输
        last_skill_pet = 0         # 最近一次出招的宠物（FSM 未更新时作为当前宠物）
        switch_blocked = False     # 换宠全部失败后暂时停止换宠
        dead_pets = set()          # 判定已阵亡/不可换的宠物 catchTime
        pet_maxhp = {}             # catchTime -> 已知最大 HP（用于过滤误命中）
        opp_species = getattr(self, "opp_species", None) or {}   # 对手 catchTime -> species
        opp_species_cur = 0        # 对手当前场上 species（用于属性克制）
        opp_style_cur = str(getattr(self, "opp_style", "") or "")  # 对手战术风格
        opp_hp_cur = None          # 对手当前场上剩余 HP（2505 remainHp，用于斩杀判断）
        opp_max_hp = None          # 对手当前场上最大 HP（用于血量比上下文）
        opp_hp_prev = {}           # 对手各宠物上一回合 HP（用于伤害校准）
        opp_hp_max_by_ct = {}      # v1.9.12 对手各宠 maxHp（2407/2505 兜底显示）
        dmg_scale = 1.0            # 威力→伤害 估算系数（对战中自适应校准）
        switch_retry_cycle = 0     # 候选耗尽后清空重试次数
        empty_switch_acks = 0      # 连续换宠空回执次数（可能我方未阵亡）
        switch_event_turn = -1     # 当前换宠事件所属回合（去重，避免重复发 2407）
        switch_denied = 0          # 本次换宠事件被拒次数
        stall_mode = False         # 停滞模式：停止发送动作，等待服务器结束
        _stall_end = 0.0           # 停滞等待截止时间（0=用默认 60 秒）
        safe_deadline_ts = 0.0     # 安全计时：等待我们行动的超时（避免 reason=2）
        need_action = False        # 当前是否“服务器在等我们出招/换宠”
        bp_checked = False         # 是否已校验服务器采纳了我们的 BP 阵容
        bp_mismatch = False        # BP 未被采纳（换宠/出招都会无效）
        bad_skills = set()         # 服务端判定无效的技能（skillID=0，保留全局兼容）
        bad_pet_skills = set()     # (catchTime, skillID) 按宠物隔离的无效技能
        _bad_counts = {}           # (catchTime, skillID) -> 连续无效次数
        zero_dmg = {}              # (catchTime, skillID) -> 连续 0 伤害次数（v1.0.58）
        item_uses = 0              # 本局吃道具次数（被控兜底，v1.0.59）
        zero_dmg_skills = set()    # 本局降权的 0 伤害技能
        _zero_check = None         # 待核对的出招样本 (pet, skill, 对手HP, 对手species)
        # ---- v1.0.60：5 表脚本引擎 ----
        _script_state = {"table": "登场", "ptr": {}, "death": False,
                         "action": None}
        server_act = 0             # 服务器 2505 上报的我方当前上场宠
        matchup_logged = False     # 本局是否已记录「对战记忆生效」
        switch_guard_until = 0     # 主动换宠冷却（回合）
        switch_out_turn = {}       # 宠物最近被换下的回合（防来回换）
        _switch_since_send = False # 发招后是否发生换宠（防误拉黑技能）
        server_act_dead = False    # 服务器认为我方当前宠已阵亡（需换宠）
        server_team = []           # 服务器实际出战宠物（BP 未采纳时用于纠偏）
        bp_adaptive = False        # BP 未采纳 → 按服务器阵容继续打

        _rejected_target = 0

        def _out_of_pp(actor):
            return _actions.exhausted(actor, (self._pet_by_ct.get(actor) or {}).get("skills") or [])

        def _has_usable_skill(actor):
            if not actor or _out_of_pp(actor):
                return False
            if actor in _no_skill_pets:
                _snap_u = _actions.remaining.get(actor) or {}
                _p_u = (getattr(self, "_pet_by_ct", {}) or {}).get(actor) or {}
                _s_u = [int(x) for x in (_p_u.get("skills") or []) if x]
                if _snap_u and any(_snap_u.get(sid, 0) > 0 for sid in _s_u):
                    _no_skill_pets.discard(actor)
                else:
                    return False
            return True

        def _bench_alive(actor):
            return [ct for ct in team
                    if ct != actor and ct not in dead_pets
                    and (team_hp.get(ct) is None or (team_hp.get(ct) or 0) > 0)
                    and ct in getattr(self, "_pet_by_ct", {})]

        def _send_skill(actor, skill, path):
            nonlocal _switch_since_send
            _blocked = ""
            if actor in dead_pets:
                _blocked = "当前宠已阵亡"
            elif (_actions.forced and _actions.active == actor):
                _blocked = "服务器要求换宠"
            elif not _actions.allowed(actor, skill):
                # v1.9.16: script/fallback may pick a skill whose server PP is now 0.
                # Try another allowed skill instead of surrendering at once.
                try:
                    _sk_all = [int(x) for x in
                               (((getattr(self, "_pet_by_ct", {}) or {}).get(actor)
                                 or {}).get("skills") or []) if x]
                    _alt = _pick_allowed_alt(
                        actor, skill, _sk_all,
                        lambda _s: _actions.allowed(actor, _s),
                        bad_skills, bad_pet_skills,
                        getattr(self.policy, "moves", {}) or {})
                except Exception:          # noqa: BLE001
                    _alt = 0
                if _alt:
                    log("  ⚑ 服务器PP快照不支持 %s → 自动改用 %s"
                        % (self.skill_name(skill), self.skill_name(_alt)))
                    skill = _alt
                else:
                    _blocked = "PP/技能快照不可用"
            if _blocked:
                _actions.stats["prevented"] += 1
                _rt("action_blocked", uid=self.uid, mode=self.mode, battle_id=_watch.battle_id,
                    turn=turn, path=path, **_actions.evidence())
                if not surrendered:
                    _anomaly_abort("服务器状态不支持当前动作（%s，%s）"
                                   % (self.pet_name_by_ct(actor),
                                      self.skill_name(skill)),
                                   "no_skill_available")
                return
            self.send(2405, int(skill).to_bytes(4, "big"))
            self._last_sent_skill = int(skill)
            _switch_since_send = False
            if path in ("no_target", "stall", "rescue"):
                _use_skill(actor, skill)
            _watch.start(time.monotonic(), turn, actor, skill, path)

        def _mark_switch():
            nonlocal switch_done_turn, _switch_since_send
            nonlocal _attack_zero_streak, _force_switch_attack, _zero_dmg_ct
            nonlocal _force_switch_zero_action, _za_pending_streak
            nonlocal _za_switch_kind, _ctrl_streak, _invalid_cnt
            _switch_since_send = True
            self._last_sent_skill = 0
            _health.reset()
            _watch.finish(time.monotonic(), "switch")
            # v1.9.13: 换宠后旧宠的“连续 0 伤害”计数不能带到新宠。
            _attack_zero_streak = 0
            _force_switch_attack = False
            _zero_dmg_ct = 0
            # v1.9.20: 任何换宠都清掉零动作换宠标记，避免带入下一只宠。
            _force_switch_zero_action = False
            _za_pending_streak = 0
            _za_switch_kind = ""
            _ctrl_streak = 0
            _invalid_cnt = 0
            try:
                switch_done_turn = turn
            except Exception:                  # noqa: BLE001
                pass
            try:
                _script_state["table"] = (
                    "死切登场" if _script_state.get("death") else "登场")
                _script_state["death"] = False
            except Exception:                  # noqa: BLE001
                pass

        def _risk_abort(reason):
            nonlocal surrendered, _surrender_retry_at_10, _surrender_live_frame
            try:
                if getattr(self, "_risk_stop", False):
                    return
                self._risk_stop = True
                self.end_reason = reason
                _rt("risk_abort", uid=int(getattr(self, "uid", 0) or 0),
                    mode=int(getattr(self, "mode", 1) or 1), reason=reason)
                log("⚑ 风控保护触发（%s）→ 发送认输 2593，等待 2506（不中途退出）并停止连打" % reason)
                if not can_surrender_2593(self.mode, turn):
                    log("  ⚑ 提示：当前 mode=%d 回合=%d，官方规则仅 6v6 且≥10 回合受理 2593 认输"
                        % (int(self.mode or 0), int(turn or 0)))
                    _surrender_retry_at_10 = (int(self.mode or 0) == 2 and int(turn or 0) < 10)
                try:
                    if self._telem is not None:
                        self._telem["risk"].append(str(reason))
                except Exception:          # noqa: BLE001
                    pass
                try:
                    self._surrender_ts = time.time()
                    _surrender_live_frame = False
                    self.send(2593, b"")
                except OSError:
                    pass
                surrendered = True
            except Exception:                  # noqa: BLE001
                pass

        def _anomaly_abort(label, reason="anomaly"):
            """出现连续无进展、状态不一致或等待超时时结束本局。"""
            nonlocal surrendered, _surrender_retry_at_10, _surrender_live_frame
            try:
                if getattr(self, "_anomaly_stop", False):
                    return
                self._anomaly_stop = True
                self.end_reason = reason
                _rt("anomaly_abort", battle_id=_watch.battle_id, uid=int(getattr(self, "uid", 0) or 0),
                    mode=int(getattr(self, "mode", 1) or 1),
                    reason=reason, label=label,
                    turn=turn)
                log("⚑ 异常对局自检：%s → 发送认输 2593，等待服务器 2506（不中途退出）" % label)
                if not can_surrender_2593(self.mode, turn):
                    log("  ⚑ 提示：当前 mode=%d 回合=%d，官方规则仅 6v6 且≥10 回合受理 2593 认输"
                        % (int(self.mode or 0), int(turn or 0)))
                    _surrender_retry_at_10 = (int(self.mode or 0) == 2 and int(turn or 0) < 10)
                try:
                    if self._telem is not None:
                        self._telem["anomaly"].append(str(reason))
                except Exception:          # noqa: BLE001
                    pass
                try:
                    self._surrender_ts = time.time()
                    _surrender_live_frame = False
                    self.send(2593, b"")
                except OSError:
                    pass
                surrendered = True
            except Exception:                  # noqa: BLE001
                pass

        try:
            if getattr(self, "_script_pkg", None) is None:
                self._script_pkg = None
                _sp_path = os.environ.get("FLASH_SCRIPT_PACKAGE", "")
                if _sp_path and os.path.isdir(_sp_path) and _PEAK_SCRIPTS is not None:
                    _pkg = _PEAK_SCRIPTS.load_package(_sp_path)
                    _pkg.attach_species(_PEAK_SCRIPTS.load_monster_names(
                        os.path.join(CP.SEER_JSON, "Monsters2.ini")))
                    self._script_pkg = _pkg
                    log("[SCRIPT] 方案加载: %s" % (_pkg.summary(),))
        except Exception as _se:                   # noqa: BLE001
            log("[SCRIPT] 方案加载失败: %r" % (_se,))
        pet_hp_max = {}            # catchTime -> 本场观察到的最大 HP
        team_hp = {}               # catchTime -> 服务端 changehps 快照里的当前 HP（权威）
        last_switch_turn = -99     # 上次换宠的回合（低血量主动换宠冷却）
        switch_done_turn = -99     # v1.3.12 本回合已成功换宠的回合（防同回合连发）
        _switch_streak = 0         # v1.4.4 连续换宠未出招次数（防来回换死循环）
        _switch_is_forced = False  # v1.6.3 本次换宠是否被迫（阵亡/服务器要求）
        _attack_zero_streak = 0    # v1.6.4 连续"攻击 0 伤害"次数
        _force_switch_attack = False  # v1.6.4 是否需要换宠破防
        _zero_dmg_nobench_logged = False  # v1.9.12 无替补继续作战只提示一次
        _zero_dmg_ct = 0           # v1.9.13 零伤害计数所属宠物（换宠后清零）
        _force_switch_zero_action = False  # v1.9.20 零动作/受控→换替补（不认输）
        _za_pending_streak = 0     # v1.9.20 触发换宠时的连续零动作/受控次数
        _za_switch_kind = ""       # v1.9.23 "control"=受控换宠；空=零动作换宠
        _ctrl_streak = 0           # v1.9.23 连续受控回合数
        _my_switch_locked = False  # v1.9.25 当前宠是否处于禁换状态（19瘫痪/32凝滞）
        _no_skill_pets = set()     # v1.9.25 本局已知无可用技能的宠（避免切出后立刻切回死循环）
        _za_switches = 0           # v1.9.20 本局因零动作/受控已换宠次数
        try:
            _za_switch_limit = max(1, min(4, int(os.environ.get("FLASH_ZA_SWITCH_LIMIT", "2") or 2)))
        except (TypeError, ValueError):
            _za_switch_limit = 2
        _invalid_cnt = 0           # v1.4.6 技能连续无效次数（风控计数）
        _desync_cnt = 0            # v1.4.6 换宠不同步次数（风控计数）
        _streak_abort = 0          # v1.4.6 连续换宠救援触发次数
        _stall_rounds = 0          # v1.4.9 对对手零进展的连续回合数
        _stall_sample_prev = None
        _non_dmg_stall_skips = 0   # v1.9.25 连续纯属性/强化/回血回合豁免无进展计数（最多连续2回合）
        _heal_last_turn = {}       # Phase C: 每宠上次残血纯回血回合（防连续站桩回血）
        _heal_count = {}           # Phase C: 每宠本局残血纯回血次数（每宠最多 2 次）
        _dmg_heal_streak = {}      # Phase D: 低威力(<120)残血吸血技连放计数（防奇异光影/残影掠无限循环）
        _surrender_retry_at_10 = False  # v1.9.25 6v6<10回合发送2593后，到达10回合自动补发一次
        _surrender_retries = 0     # v1.9.25 6v6>=10回合发2593后若仍收活帧，最多补发1次
        _surrender_live_frame = False
        _opp_ct_cur = 0            # AI Phase A: 当前对手在场 catchTime
        _live_speed_edge = {}      # AI Phase A: (my_ct, opp_ct) -> 1/-1 局内同先制实测先后手
        _live_battle_ctx = {}      # AI Phase A: 实时战场态（护盾/护罩/免疫/失明/束缚/强化）
        try:
            _stall_limit = max(3, min(15, int(os.environ.get("FLASH_STALL_ROUNDS", "5") or 5)))
        except (TypeError, ValueError):
            _stall_limit = 5
        _last_settlement = None
        self._last_sent_skill = 0
        self._dead_emitted = set()
        self._bp_server_fallback = False
        self._anomaly_stop = False # v1.4.9 异常对局自检是否已主动收尾
        self._risk_stop = False    # v1.4.6 风控保护是否已触发
        core_pet = int(getattr(self, "core_pet", 0) or 0)
        try:
            low_hp_ratio = float(os.environ.get("LOW_HP_SWITCH", "0.12"))
        except ValueError:
            low_hp_ratio = 0.20
        try:
            low_hp_core = float(os.environ.get("LOW_HP_CORE", "0.20"))
        except ValueError:
            low_hp_core = 0.30
        last_frame_ts = time.time()  # 最近收到任何服务器帧的时间（判断真·断流）
        last_log = 0.0
        team = list(_chosen)
        if not team and not getattr(self, "_bp_early", False):
            team = [p["catchTime"] for p in self.pets[:_expected]]
        skills = {}
        skill_rank = {}
        pp_used = {}
        _pol = self.policy
        self._pet_by_ct = {p["catchTime"]: p for p in self.pets}
        for p in self.pets:
            sk = 0
            if _pol:
                try:
                    sk = _pol.best_skill(p)
                except Exception:
                    sk = 0
            if not sk:
                for s in p.get("skills") or []:
                    if s:
                        sk = s
                        break
            skills[p["catchTime"]] = sk
            try:
                if _pol:
                    _rank = _pol.ranked_skills(p)
                else:
                    _rank = [(sk, 99, 0)]
            except Exception:
                _rank = [(sk, 99, 0)]
            skill_rank[p["catchTime"]] = _rank
            if _pol and sk:
                try:
                    _mv = _pol.moves.get(int(sk)) or {}
                    log("  策略: %s 属性=%s → 技能 %s（威力=%s）"
                        % (self.pet_name_by_ct(p["catchTime"]),
                           _pol.attr_of(p.get("id") or 0), self.skill_name(sk),
                           _mv.get("power")))
                except Exception:
                    pass

        def _update_hp_from_2505(body):
            """从 2505 的队伍状态解析我方宠物 HP：[pet][curHP][maxHP]；curHP=0 视为阵亡。

            为避免误命中（catchTime 也可能出现在其它字段），后续只接受 maxHP 与首次记录一致的候选。
            """
            new_dead = []
            for ct in team:
                key = ct.to_bytes(4, "big")
                positions = []
                start = 0
                while True:
                    i = body.find(key, start)
                    if i < 0:
                        break
                    positions.append(i)
                    start = i + 1
                best = None
                for pos in positions:
                    if pos + 12 > len(body):
                        continue
                    a = int.from_bytes(body[pos + 4:pos + 8], "big")
                    b = int.from_bytes(body[pos + 8:pos + 12], "big")
                    if not (0 < b <= 200000 and a <= b):
                        continue
                    known = pet_maxhp.get(ct)
                    if known is None or known == b:
                        best = (a, b)
                        break
                if best is None:
                    continue
                a, b = best
                pet_maxhp[ct] = b
                if a == 0:
                    if ct not in dead_pets:
                        dead_pets.add(ct)
                        new_dead.append(ct)
                else:
                    dead_pets.discard(ct)
            return new_dead

        def _cur_act():
            """当前应出招的宠物：优先上次确认的存活宠，其次 FSM active，最后队内首个存活宠。"""
            for cand in (last_skill_pet, getattr(fsm.state, "my_active", 0) or 0):
                if cand and cand in team and cand in skills and cand not in dead_pets:
                    return cand
            for cand in team:
                if cand in skills and cand not in dead_pets:
                    return cand
            return 0

        def skill_of(ct):
            return skills.get(ct) or 0x2711

        _osp_cache = {}

        def _adopt(order, source):
            nonlocal server_team, server_act, last_skill_pet, bp_checked, bp_adaptive, bp_mismatch
            nonlocal core_pet, switch_target, switch_pending, switch_blocked, _rejected_target
            nonlocal matchup_logged, _zero_check, _attack_zero_streak, _force_switch_attack
            nonlocal _zero_dmg_ct
            if (len(order) != _expected or len(set(order)) != _expected
                    or any(ct not in self._pet_by_ct for ct in order)):
                return
            state = FM.classify(_chosen, order, _bp["submitted"])
            if source == "2505" and state == "lead_changed" and (turn > 1 or switch_done_turn >= 0):
                state = "bench_order"  # Current actor may already have switched.
            changed = state in ("server_only", "lead_changed", "team_changed")
            server_team = list(order)
            team[:] = server_team
            self.battle_team = list(order)
            server_act = last_skill_pet = order[0]
            fsm.state.my_active = server_act
            bp_checked = True
            bp_mismatch = False
            bp_adaptive = changed
            self._bp_server_fallback = changed
            _bp.update(verified=True, fallback=changed, classification=state, source=source,
                       actual=FM.positions(order, self.pets))
            if changed or (core_pet and core_pet not in order):
                # Rebuild the reserve preference from the actual team. Never
                # change the active lead on the strength of a prediction.
                core_pet, preferred = FM.evaluate(_pol, order, self._pet_by_ct, _opponents)
                self.core_pet = core_pet
                self._bp_preferred_lead = preferred
                _bp["core_pos"], _bp["preferred_pos"] = FM.positions([core_pet, preferred], self.pets)
            if changed:
                switch_target = _rejected_target = 0
                switch_pending = switch_blocked = False
                switch_tried.clear()
                switch_out_turn.clear()
                _osp_cache.clear()
                _script_state.update(table="登场", ptr={}, action=None, death=False)
                matchup_logged = False
                _zero_check = None
                _attack_zero_streak = 0
                _force_switch_attack = False
                _zero_dmg_ct = 0
                dead_pets.intersection_update(order)
                for actor in list(team_hp):
                    if actor not in order:
                        del team_hp[actor]
                if not _bp.get("reported"):
                    _bp["reported"] = True
                    _rt("bp_fallback", uid=self.uid, **_bp)
                    log("⚠ 服务器实际出战与 BP 不同，已按实际首发重算技能、核心和替补（%s）" % state)
            log("  [BP校验] 服务器真实出战 %d 只，来源 %s，顺序 %s"
                % (len(order), source, [self.pet_name_by_ct(x) for x in order]))

        def _opp_switch_prediction():
            """v1.6.2：预测对手换人概率/目标（按回合缓存）。"""
            try:
                if not _pol or not opp_species_cur:
                    return {}
                _key = (int(turn), int(opp_species_cur),
                        int(opp_hp_cur or 0))
                if _key in _osp_cache:
                    return _osp_cache[_key]
                _team_sp = []
                try:
                    for _v in (opp_species or {}).values():
                        _sp = int(_v or 0)
                        if _sp and _sp not in _team_sp:
                            _team_sp.append(_sp)
                except Exception:              # noqa: BLE001
                    _team_sp = []
                _myp = getattr(self, "_pet_by_ct", {}).get(_cur_act() or 0)
                _ohr = 1.0
                try:
                    if opp_hp_cur is not None and opp_max_hp:
                        _ohr = max(0.0, min(
                            1.0, float(opp_hp_cur) / float(opp_max_hp)))
                except Exception:              # noqa: BLE001
                    _ohr = 1.0
                _res = _pol.predict_opp_switch(
                    opp_species_cur, _team_sp, _myp, opp_hp_ratio=_ohr)
                _osp_cache[_key] = _res
                if (_res and os.environ.get("FLASH_BATTLE_DEBUG") == "1"
                        and float(_res.get("prob") or 0) >= 0.4):
                    log("  [预判] 对手换人概率 %.0f%% 目标=%s"
                        % (100 * float(_res.get("prob") or 0),
                           [self.species_name(x) for x in
                            (_res.get("targets") or [])[:2]]))
                return _res
            except Exception:                  # noqa: BLE001
                return {}

        def _rank_for(ct):
            return _actions.rank(ct, _base_rank(ct), pp_used)

        def _base_rank(ct):
            p = getattr(self, "_pet_by_ct", {}).get(ct)
            if _pol and p:
                try:
                    _ctx = {}
                    try:
                        _myh = None if _health.degraded(ct) else team_hp.get(ct)
                        _mym = pet_hp_max.get(ct) or pet_maxhp.get(ct) or 0
                        if _myh is not None and _mym:
                            _ctx["my_hp_ratio"] = float(_myh) / float(_mym)
                        if opp_hp_cur is not None and opp_max_hp:
                            _ctx["opp_hp_ratio"] = float(opp_hp_cur) / float(opp_max_hp)
                        if opp_species_cur and _pol.kb is not None:
                            _onm = (_pol.monsters.get(int(opp_species_cur)) or {}).get("name") or ""
                            _ctx["opp_soul"] = _pol.kb.soul_score(_onm)
                            _tr = _pol.soul_traits(opp_species_cur)
                            _ctx["opp_reduce"] = 1 if _tr.get("reduce") else 0
                            _ctx["opp_immune_abn"] = 1 if _tr.get("immune_abn") else 0
                            _ctx["opp_style"] = opp_style_cur
                            if "耐久" in opp_style_cur:
                                _ctx["opp_tank"] = 1
                        try:                       # v1.6.2 对手换宠预测
                            _pred0 = _opp_switch_prediction()
                            if _pred0:
                                _ctx["opp_switch_prob"] = _pred0.get("prob")
                                _ctx["opp_pred_targets"] = _pred0.get("targets")
                        except Exception:          # noqa: BLE001
                            pass
                        # AI Phase A + Phase D:
                        # 1) 服务端 2407/2505 skillList 确认第 5 格 PP>0 时权威解锁第五技能；
                        # 2) 首回合尚未收到该宠 skillList 快照时，若登录 init 的 skill_levels[4]>0 且技能合法，直接首回合解锁，不再浪费首回合。
                        try:
                            _psk5 = [int(x) for x in (p.get("skills") or []) if x]
                            _rem5 = _actions.remaining.get(ct) or {}
                            if len(_psk5) >= 5:
                                _sid5 = _psk5[4]
                                if _rem5:
                                    if _rem5.get(_sid5, 0) > 0:
                                        _ctx["allow_fifth"] = True
                                else:
                                    _sl5 = p.get("skill_levels") or []
                                    _mv5 = (_pol.moves.get(_sid5) or {}) if _pol else {}
                                    if (len(_sl5) >= 5 and int(_sl5[4] or 0) > 0
                                            and (_mv5.get("power") or 0) > 0
                                            and (_mv5.get("pp") or 0) > 0
                                            and _sid5 not in bad_skills
                                            and (ct, _sid5) not in bad_pet_skills):
                                        _ctx["allow_fifth"] = True
                        except Exception:          # noqa: BLE001
                            pass
                        # AI Phase A: 合并实时战场态（护盾/护罩/免疫/失明/束缚/高强/连续0伤害）
                        if _live_battle_ctx:
                            _ctx.update(_live_battle_ctx)
                        if _attack_zero_streak >= 1:
                            _ctx["opp_zero_dmg"] = True
                        # v1.4.8 + AI Phase A 速度线：优先局内同先制实测先后手，其次历史速度样本/基础速度
                        _e0 = 0
                        _live_e = _live_speed_edge.get((int(ct), int(_opp_ct_cur or 0)))
                        if _live_e:
                            _e0 = int(_live_e)
                        else:
                            _spdu = (getattr(self, "_pet_speed", {}) or {}).get(int(ct))
                            if _spdu and opp_species_cur:
                                try:
                                    import speed_data as _SD0
                                    _e0, _d0 = _SD0.speed_edge(int(_spdu),
                                                               int(opp_species_cur))
                                except Exception:          # noqa: BLE001
                                    _e0 = 0
                        if _e0 or (getattr(self, "_pet_speed", {}) or {}).get(int(ct)):
                            _ctx["speed_edge"] = int(_e0)
                            try:                   # v1.5.0 遥测：速度判定分布
                                if self._telem is not None and opp_species_cur:
                                    _tk = [int(turn), int(ct)]
                                    if _tk not in self._telem["_edge_turns"]:
                                        self._telem["_edge_turns"].append(_tk)
                                        _kk = ("faster" if _e0 > 0 else
                                               ("slower" if _e0 < 0 else "unknown"))
                                        self._telem["speed"][_kk] += 1
                            except Exception:      # noqa: BLE001
                                pass
                    except Exception:              # noqa: BLE001
                        pass
                    return _pol.ranked_skills(p, opp_species_cur, ctx=_ctx or None)
                except Exception:
                    pass
            return skill_rank.get(ct) or []

        def _conservative_skill(ct):
            return _health.conservative(
                ct, _rank_for(ct), getattr(_pol, "moves", {}) or {},
                pp_used, bad_skills, bad_pet_skills,
                (self._pet_by_ct.get(ct) or {}).get("skills") or [])

        def _choose_skill(ct):
            """按强度排序选择仍有 PP 的技能；全部耗尽返回 0（调用方主动认输，避免空发被判超时）。"""
            if _health.degraded(ct):
                _safe = _conservative_skill(ct)
                _health.stats["degraded"] += 1
                _rt("hp_degraded", uid=self.uid, mode=self.mode, battle_id=_watch.battle_id,
                    turn=turn, action="conservative" if _safe else "no_usable_skill",
                    alternate=bool(_safe and _health.failed_skill and _safe != _health.failed_skill))
                log("  ⚑ HP 未知，%s" % ("使用可用保守技能" if _safe else "无可用技能，检查替补"))
                return _safe
            # v1.0.60：5 表脚本优先（对位规则 > 默认序列；按指针循环）
            try:
                _spkg = getattr(self, "_script_pkg", None)
                if _spkg is not None:
                    _petS = (getattr(self, "_pet_by_ct", {}) or {}).get(ct) or {}
                    _spidS = int(_petS.get("id") or 0)
                    _psS = _spkg.pet_of(_spidS) if _spidS else None
                    if _psS is not None:
                        _tblS = (_script_state.get("table") or "循环")
                        _seqS = _psS.sequence(_tblS, opp_species_cur)
                        if _seqS:
                            _pskS = [int(x) for x in (_petS.get("skills") or []) if x][:5]
                            _keyS = (ct, _tblS)
                            _ptrS = (_script_state["ptr"].get(_keyS, 0)) % len(_seqS)
                            _script_state["ptr"][_keyS] = _ptrS + 1
                            _tokS = _seqS[_ptrS]
                            _useS = None
                            if isinstance(_tokS, int):
                                if 1 <= _tokS <= len(_pskS):
                                    _useS = _pskS[_tokS - 1]
                                elif _tokS in _pskS:
                                    _useS = _tokS
                                elif _tokS == 1000001:
                                    _useS = next((x for x in _pskS if x > 100000), None)
                            if isinstance(_tokS, str):
                                if _tokS in ("切走", "特判切走"):
                                    _tgtS0 = None
                                    try:
                                        _tgtS0 = _pick_target(ct)
                                    except Exception:  # noqa: BLE001
                                        _tgtS0 = None
                                    if _tgtS0:
                                        _script_state["action"] = ("switch", _tgtS0)
                                        _script_state["table"] = "循环"
                                        log("  📜 脚本[%s] → 切走 %s"
                                            % (_tblS, self.pet_name_by_ct(_tgtS0)))
                                        return -1
                                elif _tokS in ("hp", "pp"):
                                    _script_state["action"] = ("item", _tokS)
                                    _script_state["table"] = "循环"
                                    log("  📜 脚本[%s] → 道具(%s)"
                                        % (_tblS, _tokS))
                                    return -2
                            if _useS and _actions.allowed(ct, _useS):
                                _nmS = ""
                                try:
                                    _nmS = ((_pol.moves.get(int(_useS)) or {}).get("name") or "") if _pol else ""
                                except Exception:      # noqa: BLE001
                                    _nmS = ""
                                log("  📜 脚本[%s] → %s" % (_tblS, self.skill_name(_useS)))
                                _script_state["table"] = "循环"
                                return _useS
            except Exception:                      # noqa: BLE001
                pass
            lst = _rank_for(ct)
            if not lst:
                if ct in _actions.remaining:
                    return 0
                lst = [(skill_of(ct), 99, 0)]
            try:
                if zero_dmg_skills:
                    _pref = [x for x in lst if (ct, x[0]) not in zero_dmg_skills]
                    _post = [x for x in lst if (ct, x[0]) in zero_dmg_skills]
                    if _pref:
                        lst = _pref + _post
            except Exception:                      # noqa: BLE001
                pass
            # 斩杀优先（Phase C 提前至残血回复之前）：预计伤害 >= 对手剩余 HP 时直接击杀；
            # Phase D：我方后手且对手 <=25% 血时，先制技达 80% 斩杀线优先抢杀
            try:
                if (opp_hp_cur and int(opp_hp_cur) > 0 and _pol):
                    _oattr = _pol.attr_of(opp_species_cur) if opp_species_cur else ""
                    _opp_hr_l = (float(opp_hp_cur) / float(opp_max_hp)) if opp_max_hp else 1.0
                    _spd_l = int(_live_speed_edge.get((int(ct), int(_opp_ct_cur or 0))) or 0)
                    _my_bound_l = bool(_live_battle_ctx.get("my_bound"))
                    _lethal = []
                    _prio_fin = []
                    for _sid, _pp, _sc in lst:
                        if (_sid in bad_skills or (ct, _sid) in bad_pet_skills
                                or not _actions.allowed(ct, _sid)):
                            continue
                        if pp_used.get((ct, _sid), 0) >= _pp:
                            continue
                        _mv = _pol.moves.get(int(_sid)) or {}
                        _pw = _mv.get("power") or 0
                        if _pw <= 0:
                            continue
                        _f = _pol.factor(_mv.get("type_name") or "", _oattr)
                        _est = (_pw * _f * dmg_scale
                                * float(_mv.get("accuracy") or 100) / 100.0)
                        _pri = int(_mv.get("priority") or 0)
                        if _est >= int(opp_hp_cur):
                            _lethal.append((_est, int(_sid), _pri))
                        elif (not _my_bound_l and _pri > 0 and _spd_l <= 0
                              and _opp_hr_l <= 0.25 and _pw >= 70 and _f >= 0.75
                              and _est >= int(opp_hp_cur) * 0.80):
                            _prio_fin.append((_pri, _est, int(_sid)))
                    if _lethal:
                        # 斩杀时优先带先制的技能（防止对手先补血/先手反杀）
                        _lethal.sort(key=lambda x: (x[2] > 0, x[0]), reverse=True)
                        _dmg_heal_streak[ct] = 0
                        return _lethal[0][1]
                    if _prio_fin:
                        _prio_fin.sort(reverse=True)
                        _dmg_heal_streak[ct] = 0
                        return _prio_fin[0][2]
            except Exception:                      # noqa: BLE001
                pass
            # 残血回复优先（Phase C 节流防站桩）：Phase D 防低威力吸血技无限循环压过 150/160 威力大招；
            # 仅当吸血/护盾攻击技本身伤害有竞争力(威力>=120 或 评分>=最高技78% 或 后手先制且连放<2次)才优先
            try:
                if _pol is not None and getattr(_pol, "kb", None) is not None and team_hp:
                    _h = team_hp.get(ct)
                    _m = pet_hp_max.get(ct) or pet_maxhp.get(ct) or 0
                    _opp_low_r = (float(opp_hp_cur) / float(opp_max_hp)) if (opp_hp_cur and opp_max_hp) else 1.0
                    _my_hr = (float(_h) / float(_m)) if (_h is not None and _m) else 1.0
                    if _h is not None and _m and _my_hr < 0.30 and _opp_low_r >= 0.25:
                        _pet = getattr(self, "_pet_by_ct", {}).get(ct) or {}
                        _sk_list = [int(x) for x in (_pet.get("skills") or []) if x][:5]
                        _rem_h = _actions.remaining.get(ct) or {}
                        _sl_h = _pet.get("skill_levels") or []
                        _spd_eh = int(_live_speed_edge.get((int(ct), int(_opp_ct_cur or 0))) or 0)
                        _top_sc = float(lst[0][2]) if lst else 0.0
                        _sc_map = {int(s0): float(sc0) for s0, _, sc0 in lst}
                        _dmg_heals, _pure_heals = [], []
                        for _idx_h, _sid in enumerate(_sk_list):
                            if _idx_h >= 4:
                                _ok5_h = (_rem_h.get(_sid, 0) > 0) if _rem_h else (
                                    len(_sl_h) >= 5 and int(_sl_h[4] or 0) > 0)
                                if not _ok5_h:
                                    continue
                            if (_sid in bad_skills or (ct, _sid) in bad_pet_skills
                                    or not _actions.allowed(ct, _sid)):
                                continue
                            _mv = _pol.moves.get(int(_sid)) or {}
                            _pp = int(_mv.get("pp") or 0)
                            if pp_used.get((ct, _sid), 0) >= _pp:
                                continue
                            _tags = _pol.skill_tags(_sid)
                            if any(t in _tags for t in ("恢复", "吸血", "护盾", "免伤")):
                                _pw_h = int(_mv.get("power") or 0)
                                _pri_h = int(_mv.get("priority") or 0)
                                _sc_h = _sc_map.get(int(_sid), 0.0)
                                if _pw_h > 0:
                                    _low_pw = _pw_h < 120
                                    if _low_pw and _dmg_heal_streak.get(ct, 0) >= 2:
                                        continue
                                    _competitive = (
                                        (not _low_pw)
                                        or (_top_sc <= 0 or _sc_h >= 0.78 * _top_sc)
                                        or (_pri_h > 0 and _spd_eh < 0)
                                    )
                                    if _competitive:
                                        _dmg_heals.append((_sc_h, _pw_h, _pri_h > 0, _sid))
                                else:
                                    _pure_heals.append((_pri_h > 0, _sid))
                        if _dmg_heals:
                            _dmg_heals.sort(reverse=True)
                            _chosen_h = _dmg_heals[0][3]
                            if _dmg_heals[0][1] < 120:
                                _dmg_heal_streak[ct] = _dmg_heal_streak.get(ct, 0) + 1
                            else:
                                _dmg_heal_streak[ct] = 0
                            log("  ♥ 残血吸血/护盾攻击优先 → %s" % self.skill_name(_chosen_h))
                            return _chosen_h
                        if (_pure_heals
                                and (turn - _heal_last_turn.get(ct, -99) >= 3)
                                and (_heal_count.get(ct, 0) < 2)
                                and not (_spd_eh < 0 and _my_hr < 0.20)):
                            _pure_heals.sort(reverse=True)
                            _chosen_h = _pure_heals[0][1]
                            _heal_last_turn[ct] = turn
                            _heal_count[ct] = _heal_count.get(ct, 0) + 1
                            _dmg_heal_streak[ct] = 0
                            log("  ♥ 残血回复优先 → %s（%d/2）"
                                % (self.skill_name(_chosen_h), _heal_count[ct]))
                            return _chosen_h
            except Exception:                      # noqa: BLE001
                pass
            # 对手残血但无法击杀 → 优先高命中技能（防 miss 翻盘）
            try:
                if (_pol is not None and opp_hp_cur and opp_max_hp
                        and float(opp_hp_cur) / float(opp_max_hp) < 0.20):
                    _acc_lst = []
                    for _sid3, _pp3, _sc3 in _rank_for(ct):
                        if (_sid3 in bad_skills or (ct, _sid3) in bad_pet_skills
                                or pp_used.get((ct, _sid3), 0) >= _pp3):
                            continue
                        _mv3 = _pol.moves.get(int(_sid3)) or {}
                        if (_mv3.get("power") or 0) <= 0:
                            continue
                        _acc_lst.append((float(_mv3.get("accuracy") or 0),
                                         float(_sc3), int(_sid3)))
                    if _acc_lst:
                        _acc_lst.sort(key=lambda x: (x[0], x[1]), reverse=True)
                        _top = _acc_lst[0]
                        # 仅当高命中技能本身有伤害价值时才用
                        if _top[1] >= 80:
                            return _top[2]
            except Exception:                      # noqa: BLE001
                pass
            # 属性技能时机：强化/控场/防御类纯属性技（严格防送头：每宠每局最多 1 次；
            # 被克制/血量<75%/对手<45%/后手对强威胁时绝不空放 0 威力属性技，优先直接打输出）
            try:
                if (os.environ.get("FLASH_UTIL_SKILLS", "1") == "1"
                        and _pol is not None and getattr(_pol, "kb", None) is not None
                        and not any(_c_u == ct for (_c_u, _s_u) in used_util)):
                    _pet2 = getattr(self, "_pet_by_ct", {}).get(ct) or {}
                    _sk2 = [int(x) for x in (_pet2.get("skills") or []) if x][:4]
                    _mh2 = pet_hp_max.get(ct) or pet_maxhp.get(ct) or 0
                    _hp2 = team_hp.get(ct)
                    _my_ratio2 = (float(_hp2) / float(_mh2)) if (_hp2 and _mh2) else 1.0
                    _opp_ratio2 = 1.0
                    try:
                        if opp_hp_cur is not None and opp_max_hp:
                            _opp_ratio2 = float(opp_hp_cur) / float(opp_max_hp)
                    except Exception:              # noqa: BLE001
                        pass
                    _opp_attr2 = _pol.attr_of(opp_species_cur) if opp_species_cur else ""
                    _my_attr2 = _pol.attr_of(_pet2.get("id") or 0)
                    _incoming2 = _pol.factor(_opp_attr2, _my_attr2)
                    _my_tr2 = _pol.soul_traits(_pet2.get("id") or 0) or {}
                    _opp_traits = (_pol.soul_traits(opp_species_cur) or {}) if opp_species_cur else {}
                    _spd_e2 = int(_live_speed_edge.get((int(ct), int(_opp_ct_cur or 0))) or 0)
                    if not _spd_e2 and opp_species_cur:
                        _spdu2 = (getattr(self, "_pet_speed", {}) or {}).get(int(ct))
                        if _spdu2:
                            try:
                                import speed_data as _SD2
                                _spd_e2 = int(_SD2.speed_edge(int(_spdu2), int(opp_species_cur))[0])
                            except Exception:      # noqa: BLE001
                                _spd_e2 = 0
                    _want_groups = []
                    # AI Phase D: 防止刚换上场或大克制优势时盲放 0 威力属性技白白吃控/被秒
                    _best_mult2 = 1.0
                    _top_sc2 = float(lst[0][2]) if lst else 0.0
                    for _s_m, _, _ in lst[:3]:
                        _mvm = _pol.moves.get(int(_s_m)) or {}
                        if (_mvm.get("power") or 0) > 0:
                            _fm = _pol.factor(_mvm.get("type_name") or "", _opp_attr2)
                            if _fm > _best_mult2:
                                _best_mult2 = _fm
                    _just_sw2 = (turn - switch_done_turn <= 1)
                    if (_my_ratio2 >= 0.75 and _opp_ratio2 >= 0.45
                            and _incoming2 <= 1.0 and _best_mult2 < 1.5
                            and _top_sc2 < 210.0):
                        if ((_opp_traits.get("control") or "控制" in opp_style_cur)
                                and not _my_tr2.get("immune_abn")
                                and not _just_sw2):
                            _want_groups.append(("defense", ("免疫异常", "护盾", "免伤")))
                        if (not _just_sw2 and _spd_e2 > 0
                                and turn <= 1 and _my_ratio2 > 0.85 and _opp_ratio2 > 0.65):
                            _want_groups.append(("buff", ("强化", "增伤")))
                    for _gname, _gtags in _want_groups:
                        for _sid2 in _sk2:
                            if (_sid2 in bad_skills
                                    or (ct, _sid2) in bad_pet_skills
                                    or (ct, _sid2) in used_util
                                    or (ct, _sid2) in zero_dmg_skills
                                    or not _actions.allowed(ct, _sid2)):
                                continue
                            _mv2 = _pol.moves.get(int(_sid2)) or {}
                            if int(_mv2.get("power") or 0) > 0:
                                continue
                            # 未知或后手速度时，仅允许带先制的防御属性技，禁止 0 先制站桩挨打
                            if _gname == "defense" and _spd_e2 <= 0 and int(_mv2.get("priority") or 0) <= 0:
                                continue
                            _pp2 = int(_mv2.get("pp") or 0)
                            if pp_used.get((ct, _sid2), 0) >= _pp2:
                                continue
                            _tags2 = _pol.skill_tags(_sid2)
                            if any(t in _tags2 for t in _gtags):
                                used_util.add((ct, _sid2))
                                _dmg_heal_streak[ct] = 0
                                log("  ✦ 属性技能(%s) → %s"
                                    % (_gname, self.skill_name(_sid2)))
                                return _sid2
            except Exception:                      # noqa: BLE001
                pass
            # PP 规划：对手血量健康时，不把低 PP 大招提前打光（保留斩杀能力）
            try:
                _pp_hi = 0.40 if "耐久" in opp_style_cur else 0.55
                if (_pol and opp_hp_cur and opp_max_hp
                        and float(opp_hp_cur) / float(opp_max_hp) > _pp_hi):
                    _usable = []
                    for _sidP, _ppP, _scP in lst:
                        if (_sidP in bad_skills or (ct, _sidP) in bad_pet_skills):
                            continue
                        if pp_used.get((ct, _sidP), 0) >= _ppP:
                            continue
                        _usable.append((_sidP, _ppP - pp_used.get((ct, _sidP), 0), _scP))
                    if len(_usable) >= 2:
                        _topP = _usable[0]
                        if _topP[1] <= 2:
                            for _sidP, _leftP, _scP in _usable[1:]:
                                if _leftP >= 4 and _scP >= 0.72 * _topP[2]:
                                    log("  ♻ PP规划：改用 %s（保留低PP大招）"
                                        % self.skill_name(_sidP))
                                    return _sidP
            except Exception:                      # noqa: BLE001
                pass
            for sid, pp, _score in lst:
                if sid in bad_skills or (ct, sid) in bad_pet_skills:
                    continue
                if pp_used.get((ct, sid), 0) < pp:
                    _dmg_heal_streak[ct] = 0
                    return sid
            return 0

        def _use_skill(ct, sid):
            pp_used[(ct, sid)] = pp_used.get((ct, sid), 0) + 1

        def _fallback_skill(ct):
            """Respect known PP and actor-specific invalid skills when recovering a 6v6 action."""
            if ct in dead_pets or (ct == _actions.active and _actions.forced):
                return 0
            if _health.degraded(ct):
                return _conservative_skill(ct)
            if self.mode == 2 or ct in _actions.remaining:
                for sid, limit, _score in (_rank_for(ct) or []):
                    if (sid and sid not in bad_skills and (ct, sid) not in bad_pet_skills
                            and pp_used.get((ct, sid), 0) < limit):
                        return sid
                # v1.9.25: 攻击技全部被清 PP/不可用时，允许回退到仍有 PP 的已知属性技
                # （避免 ranked_skills 过滤 power<=0 导致 _out_of_pp=False 却选技为空反复换宠）
                _p_fb = getattr(self, "_pet_by_ct", {}).get(ct) or {}
                _mv_map = getattr(self.policy, "moves", {}) or {}
                _snap_fb = _actions.remaining.get(ct) or {}
                for _sid_fb in (_p_fb.get("skills") or []):
                    _si_fb = int(_sid_fb or 0)
                    if not _si_fb or _si_fb in bad_skills or (ct, _si_fb) in bad_pet_skills:
                        continue
                    _mv_fb = _mv_map.get(_si_fb)
                    if not _mv_fb or int(_mv_fb.get("power") or 0) > 0:
                        continue
                    if not _actions.allowed(ct, _si_fb):
                        continue
                    if _si_fb in _snap_fb:
                        if _snap_fb[_si_fb] > 0:
                            return _si_fb
                    else:
                        _lim_fb = int(_mv_fb.get("pp") or 0)
                        if _lim_fb > 0 and pp_used.get((ct, _si_fb), 0) < _lim_fb:
                            return _si_fb
                return 0
            _p = getattr(self, "_pet_by_ct", {}).get(ct) or {}
            _skills = [int(x) for x in (_p.get("skills") or []) if x]
            for _s in _skills:
                if _s not in bad_skills and (ct, _s) not in bad_pet_skills:
                    return _s
            # 本宠技能全部被判无效：清空该宠黑名单重试（可能是被控/异常时的假无效）
            if _skills:
                log("  ⚑ 本宠技能全部被判无效，清空黑名单重试")
                for _s in _skills:
                    bad_pet_skills.discard((ct, _s))
                return _skills[0]
            try:
                return int(skill_of(ct) or 0)
            except Exception:                      # noqa: BLE001
                return 0

        def alive_list():
            hp = getattr(fsm.state, "hp", {}) or {}
            out = []
            for ct in team:
                v = hp.get(ct)
                if v is None or v > 0:
                    out.append(ct)
            return out

        _carry = self.pending
        self.pending = []
        while time.time() - t0 < max_seconds:
            frames, closed = self.read_frames(0.5)
            _watch.transport(*getattr(self, "_rx_info", (0, 0, 0)))
            if _carry:
                frames = _carry + frames
                _carry = []
            if frames:
                last_frame_ts = time.time()
            if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                try:
                    for _c, _b in frames:
                        if _c in (2394, 2404, 2407, 2503, 2504, 2505, 2506, 2405):
                            _dump_frame("S2C_%d" % _c, _b)
                        if _c == 2405:
                            log("  [时间线] 2405回执 len=%d t=%.1f"
                                % (len(_b), time.time()))
                        elif _c in (2394, 2404, 2504):
                            log("  [时间线] 窗口帧 %d len=%d t=%.1f"
                                % (_c, len(_b), time.time()))
                        elif _c == 2505:
                            pass
                        log("  [调试] 收到 %d 长度=%d %s"
                            % (_c, len(_b), _b.hex()[:240]))
                except Exception:
                    pass
            for c, b in frames:
                if surrendered and c in (2394, 2505):
                    _surrender_live_frame = True
                if c not in (2505, 2506):
                    _watch.packet(time.monotonic(), c)
                if c == 2505:
                    if b == _last_settlement:
                        if _watch.active:
                            _watch.duplicates += 1
                        continue
                    if self.mode in (1, 2):
                        try:
                            _d5 = (_SEER_BATTLE.decode_use_skill_info(b) if _SEER_BATTLE else {}) or {}
                        except Exception:
                            _d5 = {}
                        if not any(isinstance(seg, dict) and seg.get("petcatchtime")
                                   and seg.get("userID") for seg in _d5.get("segments") or []):
                            _watch.undecodable(time.monotonic())
                            continue
                    _last_settlement = b
                if c in (2401, 2502, 2503, 43706, 41635, 2504, 2595, 47341,
                         2505, 2405, 2506, 2407, 2406):
                    try:
                        fsm.on_frame("S", c, b)
                    except Exception as _e:
                        log("  [fsm] on_frame(%d) 异常: %r" % (c, str(_e)[:60]))
                if (os.environ.get("FLASH_DEBUG_BATTLE") == "1"
                        and os.environ.get("FLASH_DUMP_BATTLE") == "1"
                        and c in (2503, 2504, 2595, 2404, 2401, 2502, 43706, 41635, 2594, 2002,
                                  45143, 45144, 45137, 45139)):
                    try:
                        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                               "last_battle_frames.txt"), "a",
                                  encoding="utf-8") as _fh:
                            _fh.write("%d %d %s\n" % (c, len(b), b.hex()))
                    except Exception:
                        pass
                if c in (2504, 2595, 2505):
                    try:
                        _st = fsm.state
                        _act = getattr(_st, "my_active", 0) or 0
                        if _act and _act in skills:
                            last_skill_pet = _act
                        _opp_act = getattr(_st, "opp_active", 0) or 0
                        if _opp_act and _opp_act in opp_species:
                            opp_species_cur = opp_species[_opp_act]
                            if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                                log("  [策略] 对手场上 %s（%s）"
                                    % (self.opp_name_by_ct(_opp_act),
                                       self.policy.attr_of(opp_species_cur) if self.policy else "?"))
                        # 注意：不再用 FSM 的 hp 字典更新死亡集合（2505 段解析已权威，
                        # FSM hp 推断会误标我方存活宠为阵亡 → 非法 2405/2407）
                    except Exception:
                        pass
                if os.environ.get("FLASH_DEBUG_BATTLE") == "1" and c in (43706, 2504, 2505, 2595, 2404):
                    try:
                        _st = fsm.state
                        log("  [状态] 命令=%d 我方宠物=%d 需换宠=%s 场上=%s 血量=%s"
                            % (c, len(getattr(_st, "my_pets", {}) or {}),
                               getattr(_st, "must_switch", None),
                               self.pet_name_by_ct(getattr(_st, "my_active", 0)),
                               {self.pet_name_by_ct(k): v for k, v in
                                (getattr(_st, "hp", {}) or {}).items()}))
                    except Exception:
                        pass
                if c in (2401, 2502, 2503) and not load_sent:
                    load_sent = True
                    if "load_ms" not in _bp and getattr(self, "_bp_start", None) is not None:
                        _bp["load_ms"] = round((time.monotonic() - self._bp_start) * 1000)
                        if self._bp_stage3_sent is not None:
                            _bp["stage3_to_load_ms"] = round((time.monotonic()-self._bp_stage3_sent)*1000)
                    if getattr(self, "_bp_stage3_sent", None) is not None:
                        log("BP stage3 至首次加载帧 %d：%.2fs"
                            % (c, time.monotonic() - self._bp_stage3_sent))
                    log("S2C %d → Flash 加载握手" % c)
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
                elif c == 2441 and len(b) >= 8:
                    u, m = B.u32(b, 0), B.u32(b, 4)
                    if u == self.uid and m == 0x0A and not ready0a:
                        ready0a = True
                        log("2441 0x0a 确认 → 2441 0x38")
                        self.send(2441, (0x38).to_bytes(4, "big"))
                    elif u == self.uid and m == 0x38:
                        log("2441 0x38 确认 → 2404")
                        self.send(2404)
                elif c == 2394:
                    log("S2C 2394 战斗开始倒计时")
                    if switch_pending:
                        switch_pending = False
                        awaiting = False
                        switch_tried.clear()
                        switch_fallback_done = False
                        switch_blocked = False
                        switch_retry_cycle = 0
                        last_skill_pet = switch_target
                        _actions.active, _actions.forced = switch_target, False
                        server_act, server_act_dead = switch_target, False
                        next_action = time.time() + BP_STAGE
                        log("  λ 换宠确认（2394）→ 新宠 %s"
                            % self.pet_name_by_ct(switch_target))
                elif c == 2407 and switch_pending and len(b) < 8:
                    # A blank acknowledgement cannot confirm the proposed target.
                    # Consume it only once and process later 2505/2506 frames first.
                    empty_switch_acks += 1
                    switch_denied += 1
                    _actions.stats["switch_rejected"] += 1
                    _rejected_target = switch_target
                    switch_tried.add(switch_target)
                    switch_pending = awaiting = False
                    _rt("switch_unconfirmed", uid=self.uid, mode=self.mode,
                        battle_id=_watch.battle_id, turn=turn, attempt=empty_switch_acks)
                    log("  λ 换宠空回执，按最近结算核对场上状态")
                elif c == 2407 and len(b) >= 8:
                    try:
                        _su = B.u32(b, 0)
                    except Exception:
                        _su = 0
                    _cp2407 = None
                    try:
                        if _SEER_BATTLE is not None:
                            _cp2407 = _SEER_BATTLE.decode_change_pet_info(b)
                    except Exception:          # noqa: BLE001
                        _cp2407 = None
                    if _su != self.uid and _cp2407:
                        try:
                            _ctq = int(_cp2407.get("catchTime") or 0)
                            _hpq = int(_cp2407.get("hp") or 0)
                            _mxq = int(_cp2407.get("maxHp") or 0)
                            if _ctq and _ctq in opp_species:
                                if _mxq > 0:
                                    opp_hp_max_by_ct[_ctq] = _mxq
                                if _hpq > 0 or _mxq > 0:
                                    opp_hp_prev[_ctq] = _hpq
                                    opp_hp_cur = _hpq
                                    if _mxq > 0:
                                        opp_max_hp = _mxq
                        except Exception:      # noqa: BLE001
                            pass
                    if _su == self.uid and switch_pending:
                        _prev_active_2407 = last_skill_pet or server_act or 0
                        switch_pending = False
                        awaiting = False
                        switch_tried.clear()
                        switch_blocked = False
                        _my_switch_locked = False
                        switch_retry_cycle = 0
                        empty_switch_acks = 0
                        last_skill_pet = switch_target
                        dead_pets.discard(switch_target)
                        try:                       # v1.4.4 换宠后同步状态
                            server_act = int(switch_target) or server_act
                            server_act_dead = False
                            _actions.active, _actions.forced = server_act, False
                            _fst = fsm.state
                            _fst.my_active = switch_target
                            _fst.must_switch = False
                            _fst.pending_switch_from = 0
                            self._last_sent_skill = 0
                            try:
                                # v1.6.3：被迫换宠（阵亡/服务器要求）不算"连换"
                                if _switch_is_forced:
                                    _switch_streak = 0
                                else:
                                    _switch_streak += 1
                            except Exception:      # noqa: BLE001
                                pass
                        except Exception:          # noqa: BLE001
                            pass
                        try:
                            if (_cp2407
                                    and int(_cp2407.get("catchTime") or 0) == int(switch_target or 0)):
                                _hpq = int(_cp2407.get("hp") or 0)
                                _mxq = int(_cp2407.get("maxHp") or 0)
                                if _mxq > 0:
                                    pet_hp_max[switch_target] = max(
                                        pet_hp_max.get(switch_target) or 0, _mxq)
                                if _hpq > 0:
                                    team_hp[switch_target] = _hpq
                                    dead_pets.discard(switch_target)
                                # AI Phase D: 换宠确认帧 S2C 2407 即时注入服务端权威 skillList（含第五技能 PP）
                                if _cp2407.get("skillList"):
                                    _actions.observe_switch(switch_target, _cp2407.get("skillList"))
                        except Exception:          # noqa: BLE001
                            pass
                        if switch_target not in team_hp or (team_hp.get(switch_target) or 0) <= 0:
                            team_hp[switch_target] = (pet_hp_max.get(switch_target)
                                                      or pet_maxhp.get(switch_target) or 1)
                        next_action = time.time() + BP_STAGE * 1.3
                        try:
                            if switch_target and switch_target not in server_team:
                                server_team.append(switch_target)
                        except Exception:          # noqa: BLE001
                            pass
                        try:
                            if _prev_active_2407 and _prev_active_2407 != switch_target:
                                switch_out_turn[_prev_active_2407] = turn
                            switch_guard_until = turn + 2
                            _switch_since_send = True
                        except Exception:          # noqa: BLE001
                            pass
                        try:
                            last_skill_pet = switch_target or last_skill_pet
                            switch_done_turn = turn
                        except Exception:      # noqa: BLE001
                            pass
                        _ct2407 = 0
                        try:
                            _ct2407 = int((_cp2407 or {}).get("catchTime") or 0)
                        except Exception:          # noqa: BLE001
                            _ct2407 = 0
                        log("  λ 换宠确认（S2C 2407）→ %s"
                            % self.pet_name_by_ct(_ct2407 or switch_target))
                        try:
                            if os.environ.get("FLASH_BATTLE_EVENTS") == "1":
                                _ssp = 0
                                try:
                                    _ssp = int(((getattr(self, "_pet_by_ct", {}).get(
                                        switch_target) or {}).get("id")) or 0)
                                except Exception:
                                    _ssp = 0
                                log("[战斗] switch -> %s" % self.pet_name_by_ct(switch_target))
                        except Exception:
                            pass
                elif c == 2504:
                    if not started:
                        started = True
                    _dump_frame("S2C_2504", b)
                    if getattr(self, "_bp_start", None) is not None:
                        _bp["start_ms"] = round((time.monotonic() - self._bp_start) * 1000)
                    if getattr(self, "_bp_stage3_sent", None) is not None:
                        _bp["stage3_to_start_ms"] = round((time.monotonic() - self._bp_stage3_sent) * 1000)
                        _bp["delay_s"] = round(_bp["stage3_to_start_ms"] / 1000, 2)
                    _srv_team = _parse_2504_team(self, b)
                    _bp["parser"] = getattr(self, "_formation_source", "missing")
                    _all_opp = getattr(self, "_bp_all_opponents", None) or _opponents
                    if _all_opp and opp:
                        _opp_order, _ = FM.lineup_from_start(opp, self.mode, _all_opp, b)
                        if len(_opp_order) == _expected:
                            _map = {p.get("catchTime"): p for p in _all_opp}
                            _opponents = [_map[ct] for ct in _opp_order]
                            opp_species_cur = opp_species.get(_opp_order[0]) or opp_species_cur
                            if _pol:
                                try:
                                    opp_style_cur, _ = _pol.opp_style(_opponents)
                                except Exception:
                                    pass
                    if len(_srv_team) == _expected:
                        _adopt(_srv_team, "2504")
                    elif not _bp["submitted"]:
                        bp_mismatch = True
                        log("  [BP校验] 未完成提交且开战名单不完整，等待服务器确认阵容")
                    need_action = True
                    safe_deadline_ts = time.time() + 12.0
                    try:
                        if os.environ.get("FLASH_BATTLE_EVENTS") == "1":
                            log("[战斗] start opp=%08X" % (opp or 0))
                            try:
                                _msp_l = [self.pet_name_by_ct(_ct) for _ct in team]
                                _osp_l = [self.species_name(x) for x in
                                          (getattr(self, "opp_species", {}) or {}).values() if x]
                                log("[战斗] lineup my=%s opp=%s"
                                    % (",".join(_msp_l), ",".join(_osp_l)))
                            except Exception:
                                pass
                    except Exception:
                        pass
                    if int(getattr(self, "mode", 1) or 1) == 2:
                        next_action = time.time() + random.uniform(0.15, 0.45)
                    else:
                        next_action = time.time() + random.uniform(FIRST_MIN, FIRST_MAX)
                    _tel("event", "battle", "match_start", opp=_tel_hex(opp),
                         mode=self.mode, field=self.field)
                    _tel("snapshot", {"phase": "match_start", "turn": 0,
                                      "team": [_tel_hex(x) for x in team],
                                      "opp": _tel_hex(opp), "mode": self.mode})
                    log("⚔ S2C 2504 开战配置 len=%d" % len(b))
                elif c == 2505:
                    _sent_actor = _watch.actor if _watch.active else server_act
                    _sent_skill = self._last_sent_skill if not (_switch_since_send or surrendered) else 0
                    _ambiguous = _watch.active and _watch.changed
                    _watch.settled(time.monotonic(), _d5.get("segments") or [], self.uid)
                    _rnd = _d5.get("round") or next(
                        (s.get("round") for s in _d5.get("segments", []) if s.get("round")), 0)
                    turn += 1
                    need_action = True
                    safe_deadline_ts = time.time() + 12.0
                    awaiting = False

                    try:
                        import speed_data as _SD
                        _ob = _SD.record_battle_order(
                            _d5, self.uid, getattr(self, "_pet_stats", None),
                            opp_species,
                            moves=(_pol.moves if _pol else None))
                        if _ob:
                            if _ob.get("my_ct") and _ob.get("opp_ct") and _ob.get("live_edge"):
                                _live_speed_edge[(int(_ob["my_ct"]), int(_ob["opp_ct"]))] = int(_ob["live_edge"])
                            if _ob.get("my_speed") and os.environ.get("FLASH_SPEED_DEBUG") == "1":
                                log("[速度线] 观测：我方 %d vs %s %s%s"
                                    % (_ob["my_speed"],
                                       _SD.species_name(_ob["opp_species"])
                                       or _ob["opp_species"],
                                       "先手" if _ob["faster"] else "后手",
                                       "（含强化态）" if _ob.get("buffed") else ""))
                    except Exception:          # noqa: BLE001
                        pass
                    _ev_me = None
                    _ev_opp = None
                    _segments = _d5.get("segments") or []
                    _my_segments = [seg for seg in _segments if seg.get("userID") == self.uid
                                    and seg.get("petcatchtime")]
                    # Unchanged opponent HP is only evidence about a confirmed hit
                    # attempt. A missing or different skill must not trigger a switch.
                    if _zero_check is not None:
                        _attempt_ct, _attempt_sk = _zero_check[:2]
                        if not any(s.get("petcatchtime") == _attempt_ct
                                   and s.get("skillID") == _attempt_sk for s in _my_segments):
                            _zero_check = None
                            _attack_zero_streak = 0
                            _force_switch_attack = False
                    _actions.observe(_my_segments, _segments)
                    if _my_segments:
                        if _actions.active == switch_target and (switch_pending or _rejected_target):
                            fsm.state.my_active = _actions.active
                            fsm.state.must_switch = _actions.forced
                            switch_pending = switch_blocked = False
                            _rejected_target = 0
                            switch_tried.clear()
                            switch_target = 0
                            empty_switch_acks = switch_retry_cycle = 0
                        if _actions.active in _actions.remaining:
                            _p = _actions.remaining[_actions.active]
                            if any(v == 0 for v in _p.values()) and (_out_of_pp(_actions.active)
                                    or _p.get(_sent_skill) == 0):
                                _rt("skill_availability", uid=self.uid, mode=self.mode,
                                    battle_id=_watch.battle_id, turn=turn,
                                    unavailable=sum(v == 0 for v in _p.values()),
                                    exhausted=_out_of_pp(_actions.active), **_actions.evidence())
                    _sent_non_damage = False
                    try:
                        _mv = (getattr(self.policy, "moves", {}) or {}).get(int(_sent_skill or 0)) or {}
                        _sent_non_damage = bool(_mv) and int(_mv.get("power") or 0) <= 0
                    except Exception:              # noqa: BLE001
                        _sent_non_damage = False
                    try:
                        # v1.9.24/v1.9.25: 依据 battle_effects.ini 仅 Type=0 硬控与
                        # lockedSkillArr/_actions.locks 视为受控；Type=1 弱化/Type=2 增益(免疫/星赐/超频)不算受控。
                        _st_info = classify_status(_my_segments)
                        _locked_now = bool(
                            any(bool(x) for _r0 in (_my_segments or [])
                                for x in (_r0.get("lockedSkillArr") or []))
                            or getattr(_actions, "locks", 0))
                        _my_ctrl_now = bool(
                            _st_info["hard_control"] or _locked_now
                            or (_st_info.get("sign", {}).get("skill_blocked")
                                and not any(_r0.get("skillID") for _r0 in (_my_segments or []))))
                        _my_switch_locked = bool(_st_info["switch_locked"])
                        if (_my_ctrl_now and _my_segments
                                and not any(_r0.get("skillID") for _r0 in _my_segments)):
                            log("  ⚑ 我方 %s 处于异常/受控状态或技能被锁定，本回合未行动"
                                "（等待恢复或换宠，不计技能失败）"
                                % self.pet_name_by_ct(_sent_actor))
                        # A successful action or a control turn must not leave
                        # stale invalid-skill evidence for too_many_invalid_skills.
                        if _my_ctrl_now or any(
                                _r0.get("skillID") for _r0 in (_my_segments or [])):
                            _invalid_cnt = 0
                    except Exception:          # noqa: BLE001
                        _my_ctrl_now = False
                        _my_switch_locked = False
                    _failure = _health.observe(_my_segments, _sent_actor, _sent_skill, _rnd,
                                               sent_non_damage=_sent_non_damage,
                                               sent_controlled=_my_ctrl_now)
                    if _failure:
                        _actor = _my_segments[-1]["petcatchtime"]
                        _unknown = _failure["state"] == "unknown"
                        _rt("hp_unknown" if _unknown else "zero_action", uid=self.uid, mode=self.mode,
                            battle_id=_watch.battle_id, action=_watch.seq, turn=turn, **_failure)
                        if (not _unknown and not _ambiguous and not _my_ctrl_now
                                and _actions.allowed(_actor, _sent_skill)
                                and not getattr(_actions, "hard_control", False)):
                            _bkey = (_actor, _sent_skill)
                            _bad_counts[_bkey] = _bad_counts.get(_bkey, 0) + 1
                            if _bad_counts[_bkey] >= 2:
                                bad_pet_skills.add(_bkey)
                            _invalid_cnt += 1
                            if _invalid_cnt >= 6:
                                _risk_abort("too_many_invalid_skills")
                        _label = "HP 未下发且零动作" if _unknown else "存活但技能未生效"
                        log("  ⚑ %s，连续 %d/%d 次" % (_label, _failure["streak"], _failure["threshold"]))
                        # v1.9.24: unknown HP can still switch when bench exists.
                        _za_bench = _bench_alive(_actor)
                        _za_plan = _zero_action_plan(
                            _failure["state"], _failure["streak"], _failure["threshold"],
                            bool(_za_bench), _za_switches, _za_switch_limit)
                        if _za_plan == "wait" and _za_bench:
                            _wait_txt = ("HP 未下发但有替补" if _unknown
                                         else "当前宠存活且有替补")
                            log("  ⚑ %s → 先再等一回合观察（不认输）" % _wait_txt)
                        elif (_za_plan == "switch" and not surrendered
                              and not getattr(self, "_risk_stop", False)):
                            _force_switch_zero_action = True
                            _za_pending_streak = _failure["streak"]
                            _za_switch_kind = "zero"
                            _plan_txt = ("HP 未下发且零动作" if _unknown
                                         else "技能未生效")
                            log("  ⚑ 连续 %d 次%s → 准备换替补（不认输，已换 %d/%d 次）"
                                % (_failure["streak"], _plan_txt,
                                   _za_switches, _za_switch_limit))
                        elif (_failure["streak"] >= _failure["threshold"] and not surrendered
                              and not getattr(self, "_risk_stop", False)):
                            _anomaly_abort("%s，连续 %d 次" % (_label, _failure["streak"]),
                                           "anomaly_hp_unknown" if _unknown else "anomaly_zero_action")
                    for _seg in _segments:
                        _ct5 = _seg.get("petcatchtime") or 0
                        if not _ct5:
                            continue
                        _hp5 = _seg.get("remainHp")
                        _mh5 = _seg.get("maxHp")
                        try:
                            _uid5 = int(_seg.get("userID") or 0)
                        except Exception:
                            _uid5 = 0
                        if _uid5 == self.uid:
                            try:
                                _tl = getattr(self, "_tl_send", None)
                                _tsk = int(_seg.get("skillID") or 0)
                                _match = bool(_tl and _tl[1] == _tsk)
                                if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                                    log("  [时间线] 结算 turn=%s 我方技能=%s 宠物=%s "
                                        "与最近发招(%s)=%s"
                                        % (_seg.get("round") or "?",
                                           self.skill_name(_tsk),
                                           self.pet_name_by_ct(_ct5),
                                           self.skill_name(_tl[1]) if _tl else "-",
                                           "一致" if _match else "不一致"))
                            except Exception:          # noqa: BLE001
                                pass
                            if server_act != _ct5:
                                self._last_sent_skill = 0
                            server_act = _ct5
                            try:                       # v1.4.4 状态同步
                                if switch_target and _ct5 == switch_target:
                                    _fst = fsm.state
                                    _fst.my_active = _ct5
                                    _fst.must_switch = False
                                    _fst.pending_switch_from = 0
                                _sent_before_2505 = int(getattr(self, "_last_sent_skill", 0) or 0)
                                if (_seg.get("skillID") or 0) > 0:
                                    _switch_streak = 0
                                    _streak_abort = 0
                                    empty_switch_acks = 0
                                    switch_blocked = False
                                    try:           # v1.5.0 遥测：有效出招回合数
                                        if self._telem is not None:
                                            self._telem["skill_rounds"] += 1
                                    except Exception:      # noqa: BLE001
                                        pass
                                elif _sent_before_2505 > 0:
                                    # v1.9.27：我方已实际发送 2405 出招但被对手控场未行动，
                                    # 属于正常受控而非“连续换宠死循环”，清零 _switch_streak 防误触发风控冷却
                                    _switch_streak = 0
                                    _streak_abort = 0
                            except Exception:          # noqa: BLE001
                                pass
                            try:
                                _hpv = int(_hp5) if _hp5 is not None else -1
                            except Exception:          # noqa: BLE001
                                _hpv = -1
                            try:
                                _mhv = int(_mh5) if _mh5 is not None else -1
                            except Exception:          # noqa: BLE001
                                _mhv = -1
                            # v1.3.12：hp=0/0（双方都未知）不判阵亡
                            server_act_dead = (_hpv == 0 and _mhv > 0)
                            if _hpv > 0:
                                try:
                                    dead_pets.discard(_ct5)
                                    team_hp[_ct5] = _hpv
                                except Exception:      # noqa: BLE001
                                    pass
                            last_skill_pet = _ct5
                            if _ct5 not in server_team:
                                server_team.append(_ct5)
                            if _ct5 not in team:
                                bp_checked = False
                                if not bp_adaptive:
                                    bp_adaptive = True
                                    log("  ⚠ 服务器阵容与 BP 不一致（服务器使用 %s）"
                                        "→ 改为按服务器阵容继续战斗"
                                        % self.pet_name_by_ct(_ct5))
                                team.append(_ct5)
                            if server_act_dead:
                                team_hp[_ct5] = 0
                                dead_pets.add(_ct5)
                            elif _health.degraded(_ct5):
                                log("  ? 我方血量未下发（0/0），不判阵亡")
                            _ev_me = (_ct5, _seg.get("remainHp"), _seg.get("maxHp"),
                                      _seg.get("skillID") or 0)
                            if not _checked_2505 or not bp_checked:
                                _actual = FM.lineup_from_settlement(_seg, self._pet_by_ct, _expected)
                                if _actual:
                                    _checked_2505 = True
                                    _bp["checked_2505"] = True
                                    _existing = _bp.get("actual", [])
                                    _observed = FM.positions(_actual, self.pets)
                                    _different = set(_existing) != set(_observed)
                                    _lead_changed = (turn == 1 and switch_done_turn < 0 and _existing
                                                     and _existing[0] != _observed[0])
                                    if not bp_checked or _different or _lead_changed:
                                        if _existing and (_different or _lead_changed):
                                            _rt("bp_correction", uid=self.uid, mode=self.mode,
                                                battle_id=_watch.battle_id, source="2505",
                                                previous=_existing, actual=_observed)
                                        _adopt(_actual, "2505")
                                    else:
                                        _bp["crosscheck"] = "matched"
                            for _ch in (_seg.get("changehps") or []):
                                try:
                                    _cch = int(_ch.get("id") or 0)
                                    _hh = _ch.get("hp")
                                except Exception:      # noqa: BLE001
                                    continue
                                if not _cch or _hh is None:
                                    continue
                                try:
                                    _hh = int(_hh)
                                except Exception:      # noqa: BLE001
                                    continue
                                team_hp[_cch] = _hh
                                try:
                                    _mhch = int(_ch.get("maxhp") or 0)
                                except Exception:          # noqa: BLE001
                                    _mhch = 0
                                if _mhch > 0:
                                    if _cch in opp_species:
                                        opp_hp_max_by_ct[_cch] = _mhch
                                    else:
                                        pet_hp_max[_cch] = max(
                                            pet_hp_max.get(_cch) or 0, _mhch)
                                if _cch in opp_species:
                                    opp_hp_prev[_cch] = _hh
                                if _hh <= 0:
                                    dead_pets.add(_cch)
                                    if _cch in team:
                                        _script_state["death"] = True
                                else:
                                    dead_pets.discard(_cch)
                            if isinstance(_hp5, int):
                                if isinstance(_mh5, int) and _mh5 > 0:
                                    pet_hp_max[_ct5] = max(pet_hp_max.get(_ct5) or 0, _mh5)
                                if _hp5 <= 0:
                                    _mh5i = _mh5 if isinstance(_mh5, int) else 0
                                    if _mh5i > 0:
                                        if _ct5 not in dead_pets:
                                            log("  ♥ 我方 %s 阵亡（服务端确认）"
                                                % self.pet_name_by_ct(_ct5))
                                        dead_pets.add(_ct5)
                                    # else: 0/0 未下发，不判阵亡
                                else:
                                    dead_pets.discard(_ct5)
                        else:
                            _opp_ct_cur = _ct5
                            _sp5 = opp_species.get(_ct5)
                            if _sp5:
                                if _sp5 != opp_species_cur:
                                    opp_hp_cur = None
                                    _script_state["table"] = "中切登场"
                                opp_species_cur = _sp5
                            _ev_opp = (_ct5, _seg.get("remainHp"), _seg.get("maxHp"),
                                       _seg.get("skillID") or 0)
                            try:
                                if not (_seg.get("remainHp") or _seg.get("maxHp")):
                                    opp_hp_cur = opp_max_hp = None
                                    _zero_check = None
                                elif _seg.get("remainHp") is not None:
                                    _new_hp = int(_seg.get("remainHp"))
                                    _prev_hp = opp_hp_prev.get(_ct5)
                                    if (_prev_hp is not None and _prev_hp > _new_hp
                                            and _new_hp > 0):
                                        _dmg = _prev_hp - _new_hp
                                        _lsk = int(getattr(self, "_last_sent_skill", 0) or 0)
                                        _lmv = (_pol.moves.get(_lsk) or {}) if _pol else {}
                                        _lpow = int(_lmv.get("power") or 0)
                                        _oattr = _pol.attr_of(opp_species.get(_ct5) or 0) if _pol else ""
                                        _lf = _pol.factor(_lmv.get("type_name") or "", _oattr) if _pol else 1.0
                                        _lacc = float(_lmv.get("accuracy") or 100) / 100.0
                                        _base = _lpow * _lf * _lacc
                                        if _base > 30:
                                            _sample = max(0.8, min(6.0, _dmg / _base))
                                            dmg_scale = dmg_scale * 0.8 + _sample * 0.2
                                    opp_hp_prev[_ct5] = _new_hp
                                    opp_hp_cur = _new_hp
                                    if _new_hp <= 0:
                                        _script_state["table"] = "击杀"
                                    # v1.0.58：核对我方上一次技能是否造成伤害
                                    try:
                                        if _zero_check is not None:
                                            _zc_ct, _zc_sk, _zc_hp, _zc_sp = _zero_check
                                            if opp_species_cur == _zc_sp:
                                                if _new_hp == _zc_hp:
                                                    _zc = zero_dmg.get((_zc_ct, _zc_sk), 0) + 1
                                                    zero_dmg[(_zc_ct, _zc_sk)] = _zc
                                                    if _zc >= 2:
                                                        zero_dmg_skills.add((_zc_ct, _zc_sk))
                                                        log("  ⚠ 技能 %s 连续 0 伤害 → 本局降权"
                                                            % self.skill_name(_zc_sk))
                                                    # v1.6.4：连续攻击 0 伤害 → 准备换宠破防
                                                    if _zc_ct != _zero_dmg_ct:
                                                        _zero_dmg_ct = _zc_ct
                                                        _attack_zero_streak = 0
                                                    _attack_zero_streak += 1
                                                    if _attack_zero_streak >= 2:
                                                        _force_switch_attack = True
                                                        log("⚑ 连续 %d 次攻击 0 伤害 → 准备换宠破防"
                                                            % _attack_zero_streak)
                                                else:
                                                    # v1.6.5：对手回血/伤害后血量上升，不算 0 伤害
                                                    zero_dmg.pop((_zc_ct, _zc_sk), None)
                                                    _attack_zero_streak = 0
                                                    _force_switch_attack = False
                                                    _zero_dmg_ct = 0
                                            else:
                                                _attack_zero_streak = 0
                                                _force_switch_attack = False
                                                _zero_dmg_ct = 0
                                            _zero_check = None
                                    except Exception:      # noqa: BLE001
                                        _zero_check = None
                                if _seg.get("maxHp") is not None:
                                    opp_max_hp = int(_seg.get("maxHp"))
                                    if opp_max_hp > 0:
                                        opp_hp_max_by_ct[_ct5] = opp_max_hp
                            except Exception:      # noqa: BLE001
                                pass
                    # A settlement consumes this action. Extra segments or a
                    # subsequent frame before the next send cannot reuse it.
                    self._last_sent_skill = 0
                    if _ev_me:
                        _ev_me = _fill_hp_fallback(_ev_me, team_hp, pet_hp_max, pet_maxhp)
                    if _ev_opp:
                        _ev_opp = _fill_hp_fallback(_ev_opp, opp_hp_prev, opp_hp_max_by_ct)
                    # v1.9.23/v1.9.25: 我方硬控/技能锁定/本回合未出招时，不把“对手HP未降”算作无进展；
                    # 仅在“硬控且确实未出招”时累计 _ctrl_streak，避免增益(免疫/星赐/超频)误触发受控换宠。
                    # 同时解析对手 signInfo 护盾/护罩进展，并对最多连续 2 回合的纯属性/强化/回血技能豁免无进展。
                    _st_stall = classify_status(_my_segments)
                    _stall_ctrl = bool(
                        _st_stall["hard_control"]
                        or any(bool(_x) for _r0 in (_my_segments or [])
                               for _x in (_r0.get("lockedSkillArr") or []))
                        or getattr(_actions, "locks", 0))
                    _stall_noact = not any(
                        _r0.get("skillID") for _r0 in (_my_segments or []))
                    if _sent_non_damage and not _stall_noact and not _stall_ctrl:
                        _non_dmg_stall_skips += 1
                        _non_dmg_exempt = (_non_dmg_stall_skips <= 2)
                    else:
                        _non_dmg_stall_skips = 0
                        _non_dmg_exempt = False
                    _stall_skip = bool(_stall_ctrl or _stall_noact or _non_dmg_exempt)
                    _opp_segs_s = [
                        _s0 for _s0 in (_segments or [])
                        if _s0.get("userID") and _s0.get("userID") != self.uid]
                    _opp_sign_s = classify_sign_info(_opp_segs_s)
                    # AI Phase A + Phase C: 更新实时战场态（含数值强化等级/回合增益/上回合连招衔接）
                    try:
                        _my_slist = (_my_segments[-1].get("statusList") or []) if _my_segments else []
                        _op_slist = (_opp_segs_s[-1].get("statusList") or []) if _opp_segs_s else []
                        _my_blind = bool(len(_my_slist) > 20 and _my_slist[20])
                        _my_bound = bool(len(_my_slist) > 28 and _my_slist[28])
                        _my_debuff = any(
                            len(_my_slist) > _di and _my_slist[_di]
                            for _di in (1, 2, 4, 5, 10, 11, 13, 16, 20, 28, 29, 30, 31, 32, 36, 44))
                        _opp_imm_abn_now = any(
                            len(_op_slist) > _ii and _op_slist[_ii]
                            for _ii in (17, 18, 21))
                        _opp_blv_now = max(
                            [int(_s0.get("battleLv") or 0) for _s0 in _opp_segs_s] or [0])
                        _my_blv_now = min(
                            [int(_s0.get("battleLv") or 0) for _s0 in (_my_segments or [])] or [0])
                        _opp_turn_buff_now = bool(
                            _opp_imm_abn_now
                            or any(len(_op_slist) > _bi and _op_slist[_bi]
                                   for _bi in (33, 34, 35, 42, 43))
                            or any(int(_it.get("roundNum") or 0) > 0
                                   for _s0 in _opp_segs_s
                                   for _it in (_s0.get("signInfo") or [])
                                   if isinstance(_it, dict)))
                        _just_stripped = False
                        _just_buffed = False
                        if _pol is not None and _my_segments:
                            _landed_sk = int(_my_segments[-1].get("skillID") or 0)
                            if _landed_sk > 0:
                                _ltags = _pol.skill_tags(_landed_sk)
                                _just_stripped = any(
                                    t in _ltags for t in ("消除强化", "吸强", "消强", "强化反转", "消除回合", "效果无效"))
                                _just_buffed = any(t in _ltags for t in ("强化", "增伤"))
                        _live_battle_ctx = {
                            "opp_has_shield": bool(_opp_sign_s.get("has_shield") and not _opp_sign_s.get("has_barrier")),
                            "opp_has_barrier": bool(_opp_sign_s.get("has_barrier")),
                            "opp_has_immune": bool(_opp_sign_s.get("has_immune")),
                            "opp_has_turn_buff": _opp_turn_buff_now,
                            "opp_immune_abn_now": _opp_imm_abn_now,
                            "opp_boosted": _opp_blv_now > 0,
                            "opp_battle_lv": _opp_blv_now,
                            "my_battle_lv": _my_blv_now,
                            "my_blind": _my_blind,
                            "my_bound": _my_bound,
                            "my_has_debuff": _my_debuff,
                            "just_stripped": _just_stripped,
                            "just_buffed": _just_buffed,
                        }
                    except Exception:              # noqa: BLE001
                        _live_battle_ctx = {}
                    _opp_shield_s = (
                        int(_opp_sign_s["shield_value"])
                        if _opp_sign_s.get("has_shield") else None)
                    _dealt_dmg_s = any(
                        (int(_s0.get("lostHP") or 0) > 0
                         or int(_s0.get("realHurtHp") or 0) > 0)
                        for _s0 in (_my_segments or []))
                    _stall_actor = (_my_segments[-1].get("petcatchtime")
                                    if _my_segments else 0)
                    if _stall_ctrl and _stall_noact and _stall_actor:
                        _ctrl_streak += 1
                    else:
                        _ctrl_streak = 0
                    if (_ctrl_streak >= 2 and not surrendered
                            and not _force_switch_zero_action
                            and not switch_pending and not switch_blocked
                            and not stall_mode):
                        if _my_switch_locked:
                            log("  ⚑ 连续 %d 回合受控但处于禁换状态（瘫痪/凝滞），暂不主动换宠"
                                % _ctrl_streak)
                            _ctrl_streak = 0
                        else:
                            _ctrl_bench = _bench_alive(_stall_actor)
                            _ctrl_alive = bool(
                                _stall_actor and _stall_actor not in dead_pets
                                and (team_hp.get(_stall_actor) is None
                                     or (team_hp.get(_stall_actor) or 0) > 0))
                            if (_ctrl_bench and _ctrl_alive
                                    and _za_switches < _za_switch_limit):
                                _force_switch_zero_action = True
                                _za_pending_streak = _ctrl_streak
                                _za_switch_kind = "control"
                                log("  ⚑ 连续 %d 回合受控无法行动 → 准备换替补"
                                    "（不认输，已换 %d/%d 次）"
                                    % (_ctrl_streak, _za_switches, _za_switch_limit))
                                _ctrl_streak = 0
                    _stall_sample_prev, _stall_rounds = _stall_sample(
                        _stall_sample_prev, _stall_rounds, _rnd or turn, _ev_me, _ev_opp,
                        skip=_stall_skip, opp_shield=_opp_shield_s, dealt_damage=_dealt_dmg_s)
                    if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                        try:
                            if os.environ.get("FLASH_DUMP_BATTLE") == "1":
                                try:
                                    with open(os.path.join(
                                            os.path.dirname(os.path.abspath(__file__)),
                                            "last_battle_frames.txt"), "a",
                                              encoding="utf-8") as _fh:
                                        _fh.write("2505 %d %s\n"
                                                  % (len(b), b.hex()))
                                except Exception:
                                    pass
                            _d = _SEER_BATTLE.decode_use_skill_info(b) if _SEER_BATTLE else {}
                            _segs = _d.get("segments") or []
                            _reqs = [x.get("requireSwitchCatchTime") for x in _segs
                                     if x.get("requireSwitchCatchTime")]
                            log("  [解析] 2505 长度=%d 回合=%s 段数=%d 要求换宠=%s"
                                % (len(b), _d.get("round"), len(_segs),
                                   [self.pet_name_by_ct(x) for x in _reqs]))
                        except Exception as _e:
                            log("  [dec] 2505 解析失败: %r" % (_e,))
                    try:
                        if len(b) >= 16:
                            _actor = B.u32(b, 0)
                            _pet = B.u32(b, 12)
                            if _actor != self.uid and _pet in opp_species:
                                opp_species_cur = opp_species[_pet]
                                if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                                    log("  [策略] 对手场上 %s（%s）"
                                        % (self.opp_name_by_ct(_pet),
                                           self.policy.attr_of(opp_species_cur) if self.policy else "?"))
                            elif _actor == self.uid and _pet:
                                last_skill_pet = _pet
                    except Exception:
                        pass
                    try:
                        _new_dead = [x for x in team if x in dead_pets]
                    except Exception:
                        _new_dead = []
                    try:
                        if os.environ.get("FLASH_BATTLE_EVENTS") == "1" and (
                                _ev_me or _ev_opp):
                            _mp = self.pet_name_by_ct(_ev_me[0]) if _ev_me else "-"
                            _mhp = ("%s/%s" % (_ev_me[1], _ev_me[2])) if _ev_me else "-"
                            _msk = (int(_ev_me[3]) if _ev_me else 0)
                            _op = self.opp_name_by_ct(_ev_opp[0]) if _ev_opp else "-"
                            _ohp = ("%s/%s" % (_ev_opp[1], _ev_opp[2])) if _ev_opp else "-"
                            _osk = (int(_ev_opp[3]) if _ev_opp else 0)
                            _msp = _osp = 0
                            try:
                                if _ev_me:
                                    _msp = int(((getattr(self, "_pet_by_ct", {}).get(
                                        _ev_me[0]) or {}).get("id")) or 0)
                                if _ev_opp:
                                    _osp = int(((getattr(self, "opp_species", {}) or {}).get(
                                        _ev_opp[0])) or 0)
                            except Exception:
                                _msp = _osp = 0
                            log("[战斗] r=%d my=%s hp=%s sk=%s opp=%s hp=%s"
                                % (turn, _mp, _mhp or "-", self.skill_name(_msk),
                                   _op, _ohp or "-"))
                        if (os.environ.get("FLASH_BATTLE_EVENTS") == "1"
                                and _new_dead):
                            _fresh = [x for x in _new_dead
                                      if x not in getattr(self, "_dead_emitted", set())]
                            if _fresh:
                                self._dead_emitted = getattr(
                                    self, "_dead_emitted", set()) | set(_fresh)
                                log("[战斗] death %s"
                                    % ",".join(self.pet_name_by_ct(x) for x in _fresh))
                                try:
                                    _dsp = []
                                    for _ct in _fresh:
                                        _p = (getattr(self, "_pet_by_ct", {}) or {}).get(_ct) or {}
                                        if _p.get("id"):
                                            _dsp.append(str(int(_p["id"])))
                                    if _dsp:
                                        log("[战斗] deathSp=%s" % ",".join(
                                            self.pet_name_by_ct(x) for x in _fresh))
                                except Exception:
                                    pass
                    except Exception:
                        pass
                    switch_blocked = False
                    _fb_switch_tries = 0
                    if int(getattr(self, "mode", 1) or 1) == 2:
                        next_action = time.time() + random.uniform(0.15, 0.45)
                    else:
                        next_action = time.time() + random.uniform(2.0, 4.0)
                    _snap = {"turn": turn}
                    try:
                        _st = fsm.state
                        _snap = {"phase": getattr(_st, "phase", ""),
                                 "turn": getattr(_st, "round", 0) or turn,
                                 "my_active": _tel_hex(getattr(_st, "my_active", 0) or 0),
                                 "opp_active": _tel_hex(getattr(_st, "opp_active", 0) or 0),
                                 "hp": _tel_hp_map(getattr(_st, "hp", {})),
                                 "must_switch": bool(getattr(_st, "must_switch", False)),
                                 "alive_self": int(getattr(_st, "alive_self", 0) or 0)}
                    except Exception:            # noqa: BLE001
                        pass
                    _tel("snapshot", _snap)
                    log("  2505 回合结算 #%d" % turn)
                elif c == 2506:
                    _watch.finish(time.monotonic(), "battle_end")
                    try:
                        if os.environ.get("FLASH_BATTLE_EVENTS") == "1":
                            log("[战斗] end rounds=%d" % turn)
                    except Exception:
                        pass
                    try:
                        _res = fsm.state.result
                    except Exception:
                        _res = None
                    _end = {"won": None, "roundNum": None, "rounds": turn,
                            "duration": round(time.time() - t0, 2)}
                    self.stat_won = FM.known_winner(_res, self.uid, opp)
                    try:
                        self.stat_reason = (_res.get("reason")
                                            if isinstance(_res, dict) else None)
                    except Exception:          # noqa: BLE001
                        self.stat_reason = None
                    _end["won"] = self.stat_won
                    if isinstance(_res, dict):
                        _end["roundNum"] = _res.get("roundNum")
                    _tel("event", "battle", "match_end", **_end)
                    self.stat_rounds = turn
                    self.stat_battle_sec = round(time.time() - t0, 2)
                    _rt("bp_result", uid=self.uid, mode=self.mode, battle_id=_watch.battle_id,
                        verified=bool(_bp.get("verified")), fallback=_bp.get("fallback"),
                        classification=_bp["classification"], source=_bp.get("source"),
                        won=self.stat_won, completed=True, rounds=turn,
                        reason=_res.get("reason") if isinstance(_res, dict) else None,
                        stage3_to_start_ms=_bp.get("stage3_to_start_ms"))
                    _won_txt = ("胜" if self.stat_won else
                                ("负" if self.stat_won is not None else "?"))
                    _rr = _res.get("reason") if isinstance(_res, dict) else None
                    _rd = _res.get("roundNum") if isinstance(_res, dict) else None
                    log("🏁 战斗结束 结果=%s 回合=%s reason=%s"
                        % (_won_txt, _rd if _rd is not None else turn, _rr))
                    log("[统计] 战斗耗时 %.1fs 回合 %d 结果 %s"
                        % (self.stat_battle_sec, self.stat_rounds,
                           "胜" if self.stat_won else ("负" if self.stat_won is not None else "?")))
                    # 战斗结束回血：官方抓包中 2506 后并没有 47136，默认不发
                    if os.environ.get("FLASH_HEAL_AFTER_BATTLE", "0") != "1":
                        return True
                    try:
                        self.send(47136)
                        time.sleep(0.1)
                        self.read_frames(0.8)
                        log("  ♥ 已发送免费治疗 47136（回血/回 PP）")
                    except OSError:
                        pass
                    try:
                        _heal_ok = False
                        _heal_wait = time.time() + 3.0
                        while time.time() < _heal_wait:
                            _hf, _hc = self.read_frames(0.4)
                            for _c2, _b2 in _hf:
                                if _c2 == 47136:
                                    _heal_ok = True
                                else:
                                    self.pending.append((_c2, _b2))
                            if _heal_ok or _hc:
                                break
                        if not _heal_ok:
                            log("  ♥ 回血未收到确认（忽略，下一局前会做完整回血）")
                        log("[HEAL] %s" % ("ok" if _heal_ok else "no_ack"))
                    except Exception as _e:  # noqa: BLE001
                        log("  ♥ 回血确认异常（忽略）: %r" % (str(_e)[:60],))
                    return True
            if not started:
                if closed:
                    log("战斗前断线")
                    self.end_reason = "disconnect"
                    _tel("error", "battle", "disconnect", phase="before_start",
                         turns=turn)
                    return False
                try:
                    _start_to = float(os.environ.get("BATTLE_START_TIMEOUT", "180"))
                except ValueError:
                    _start_to = 120.0
                if time.time() - t0 > _start_to:
                    log("战斗未开始（%.0f 秒内未收到 2503/2504），按认输安全退出" % _start_to)
                    self.end_reason = "no_battle_start"
                    self.need_surrender = True
                    return False
                continue
            # Process a final 2506 first, but never act on a known closed transport.
            if closed:
                _watch.finish(time.monotonic(), "closed")
                self.end_reason = "disconnect"
                _tel("error", "battle", "disconnect", phase="in_battle", turns=turn, started=True)
                log("战斗中连接已关闭，停止本局操作")
                return False
            # 出招/换人决策
            now = time.time()
            # v1.9.13/v1.9.25: 已发送 2593 认输，正常等待 2506；
            # 若 6v6 跨入第 10 回合或 >=10 回合仍收到对局活帧，最多补发 1 次 2593；超时仍不发 2594。
            if started and surrendered and getattr(self, "_surrender_ts", 0):
                if _surrender_retry_at_10 and can_surrender_2593(self.mode, turn):
                    _surrender_retry_at_10 = False
                    _surrender_live_frame = False
                    self._surrender_ts = now
                    log("⚑ 6v6 已到达第 %d 回合（≥10），补发认输 2593 等待服务器 2506" % turn)
                    try:
                        self.send(2593, b"")
                    except OSError:
                        pass
                elif (_surrender_live_frame and _surrender_retries < 1
                      and can_surrender_2593(self.mode, turn)
                      and now - float(self._surrender_ts) >= 5.0):
                    _surrender_retries += 1
                    _surrender_live_frame = False
                    self._surrender_ts = now
                    log("⚑ 对局仍在继续，补发认输 2593（1/1）等待服务器 2506")
                    try:
                        self.send(2593, b"")
                    except OSError:
                        pass
                elif now - float(self._surrender_ts) > 25.0:
                    log("⚑ 已发送认输 2593 但 25 秒未收到 2506 → 结束本局等待（未发送 2594）")
                    self.end_reason = self.end_reason or "surrender_timeout"
                    return False
            # v1.4.9 异常对局自检：
            if (started and not surrendered
                    and not getattr(self, "_anomaly_stop", False)):
                try:
                    _elps = now - t0
                except Exception:              # noqa: BLE001
                    _elps = 0.0

                _long_reason = _long_stall_check(
                    turn, _elps, _stall_rounds, max_seconds, _stall_limit)
                if _long_reason:
                    _long_done = False
                    if (_long_reason[1] == "anomaly_long_stall"
                            and not surrendered and not switch_pending
                            and not switch_blocked and not stall_mode
                            and not _my_switch_locked
                            and not getattr(self, "_risk_stop", False)):
                        _long_cur = _cur_act()
                        _long_bench = _bench_alive(_long_cur)
                        _long_alive = bool(
                            _long_cur and _long_cur not in dead_pets
                            and (team_hp.get(_long_cur) is None
                                 or (team_hp.get(_long_cur) or 0) > 0))
                        if (_long_bench and _long_alive
                                and _za_switches < _za_switch_limit):
                            _force_switch_zero_action = True
                            _za_pending_streak = _stall_rounds
                            _za_switch_kind = "stall"
                            log("  ⚑ 连续 %d 回合无有效进展但当前宠存活且有替补"
                                " → 准备换替补（不认输，已换 %d/%d 次）"
                                % (_stall_rounds, _za_switches, _za_switch_limit))
                            _stall_rounds = 0
                            _stall_sample_prev = None
                            _long_done = True
                    if (not _long_done and _long_reason[1] == "anomaly_long_stall"
                            and not can_surrender_2593(self.mode, turn)):
                        log("  ⚑ 当前模式/回合（mode=%d r=%d）不支持 2593 认输，继续自然作战等待正常结束"
                            % (int(self.mode or 0), int(turn or 0)))
                        _stall_rounds = 0
                        _stall_sample_prev = None
                        _long_done = True
                    if not _long_done:
                        _anomaly_abort(_long_reason[0], _long_reason[1])
            try:
                _surr_r = int(float(os.environ.get("SURRENDER_AFTER_ROUNDS", "0") or 0))
            except ValueError:
                _surr_r = 0
            if _surr_r and started and not surrendered and turn >= _surr_r:
                surrendered = True
                log("⚑ 达到认输回合（%d 回合），发送认输 2593（不发送 2594）" % _surr_r)
                try:
                    self._surrender_ts = time.time()
                    self.send(2593, b"")
                except OSError:
                    pass
            # One outstanding skill owns the wait in both modes. No switch, alternate
            # skill or other retry timers may race it, even on the opening turn.
            if _watch.active:
                if not surrendered:
                    _tick = time.monotonic()
                    _decision = _watch.poll(
                        _tick, (self.mode == 1 or os.environ.get("FLASH_6V6_RESEND", "1") == "1")
                        and not switch_pending and not stall_mode and not bp_mismatch)
                    if _decision != "hold":
                        log("⚑ %s 等待结算 %.1fs 观察=%s 处理=%s"
                            % ("6v6" if self.mode == 2 else "3v3",
                               _tick - _watch.start_ts, _watch.signal(), _decision))
                    if _decision == "retry_once":
                        try:
                            _send_skill(_watch.actor, _watch.skill, "silent_retry")
                        except OSError:
                            _watch.finish(time.monotonic(), "send_error")
                            self.end_reason = "disconnect"
                            return False
                    elif _decision == "abort":
                        _reason = _watch.timeout_reason()
                        _anomaly_abort("等待结算 %.1f 秒，未收到可用结算（%s）"
                                       % (_tick - _watch.start_ts, _watch.signal()), _reason)
                continue

            must_switch = bool(_actions.forced or getattr(fsm.state, "must_switch", False))
            cur = _cur_act() or (getattr(fsm.state, "my_active", 0) or last_skill_pet)

            def _pick_target(exclude, exclude_core=False):
                _hp_now = {}
                try:
                    _hp_now = getattr(fsm.state, "hp", {}) or {}
                except Exception:
                    _hp_now = {}
                cands = [ct for ct in team
                         if ct != exclude and ct not in switch_tried
                         and ct not in dead_pets
                         and _has_usable_skill(ct)
                         and not (team_hp.get(ct) == 0)
                         and not (_hp_now.get(ct) == 0)
                         and not (turn - switch_out_turn.get(ct, -99) <= 2)]
                if exclude_core and core_pet and len(cands) > 1:
                    _nc = [ct for ct in cands if ct != core_pet]
                    if _nc:
                        cands = _nc
                # v1.0.62：脚本包 切换.ini 优先
                try:
                    _spkg_sw = getattr(self, "_script_pkg", None)
                    if _spkg_sw is not None and cands:
                        _osp = int(opp_species_cur or 0)
                        _lists = []
                        _sd = _spkg_sw.switch_death.get(_osp)
                        _sa = _spkg_sw.switch_active.get(_osp)
                        if must_switch and _sd:
                            _lists.append(_sd)
                        if _sa:
                            _lists.append(_sa)
                        if _sd:
                            _lists.append(_sd)
                        for _seq in _lists:
                            for _spw in _seq:
                                for _ctw in cands:
                                    _ppp = getattr(self, "_pet_by_ct", {}).get(_ctw) or {}
                                    if int(_ppp.get("id") or 0) == int(_spw):
                                        log("  ⇢ 切换脚本命中 %s → %s"
                                            % (self.species_name(_spw),
                                               self.pet_name_by_ct(_ctw)))
                                        return _ctw
                except Exception:                  # noqa: BLE001
                    pass

                # v1.0.73：BP 未采纳时，只允许换成服务器实际使用过的宠物
                if bp_adaptive:
                    _st = [c for c in cands if c in server_team]
                    if not _st:
                        return 0
                    cands = _st
                # 保留核心宠：有其它可选时，核心宠放最后
                if core_pet and core_pet in cands and len(cands) > 1:
                    cands = [c for c in cands if c != core_pet] + [core_pet]
                if not cands:
                    return 0
                _pol2 = self.policy
                target = 0
                if _pol2:
                    try:
                        _pets_alive = [self._pet_by_ct[x] for x in cands
                                       if x in getattr(self, "_pet_by_ct", {})]
                        _hp_r_map = {}
                        for _xct in cands:
                            _xh = team_hp.get(_xct)
                            _xm = pet_hp_max.get(_xct) or pet_maxhp.get(_xct) or 0
                            if _xh is not None and _xm:
                                _hp_r_map[_xct] = float(_xh) / float(_xm)
                        target = _pol2.best_switch(
                            _pets_alive, opp_species_cur,
                            exclude=[exclude],
                            speeds=getattr(self, "_pet_speed", None),
                            core_ct=core_pet,
                            opp_controlling=bool(_actions.hard_control or _ctrl_streak >= 1),
                            hp_map=_hp_r_map or None)
                    except Exception:
                        target = 0
                if target not in cands:
                    target = cands[0]
                return target

            if _rejected_target and not surrendered:
                _rejected_target = 0
                _actor = _actions.active or server_act or last_skill_pet
                _can_resume = (_actor in team and _actor not in dead_pets
                               and not must_switch and not server_act_dead
                               and team_hp.get(_actor, 0) > 0 and not _out_of_pp(_actor)
                               and _fallback_skill(_actor))
                if _can_resume:
                    last_skill_pet = server_act = _actor
                    fsm.state.my_active = _actor
                    switch_blocked = False
                    last_switch_turn = turn
                    need_action = True
                    next_action = now + 0.5
                    _rt("switch_recovery", uid=self.uid, mode=self.mode, battle_id=_watch.battle_id,
                        turn=turn, action="resume_confirmed")
                else:
                    target = _pick_target(_actor)
                    if target and empty_switch_acks < 3:
                        switch_tried.add(target)
                        switch_target = target
                        switch_pending = _switch_is_forced = True
                        switch_blocked = False
                        switch_deadline = now + 6.0
                        _mark_switch()
                        self.send(2407, target.to_bytes(4, "big"))
                        _rt("switch_recovery", uid=self.uid, mode=self.mode, battle_id=_watch.battle_id,
                            turn=turn, action="different_target")
                    else:
                        _anomaly_abort("换宠未确认，缺少可用目标或已经尝试三次", "switch_unconfirmed")
                continue

            # 换宠超时未确认 → 换下一个候选；全部试完就停止换宠
            _excl = last_skill_pet if (last_skill_pet and last_skill_pet in dead_pets) else cur
            if (switch_pending and now > switch_deadline
                    and not stall_mode and not switch_blocked):
                target = _pick_target(_excl)
                if target:
                    switch_tried.add(target)
                    switch_target = target
                    switch_deadline = now + 6.0
                    _switch_is_forced = True
                    _mark_switch(); self.send(2407, target.to_bytes(4, "big"))
                    need_action = False
                    log("  λ 换宠未确认 → 重试换宠 %s" % self.pet_name_by_ct(target))
                else:
                    switch_pending = False
                    awaiting = False
                    if switch_retry_cycle < 1:
                        switch_retry_cycle += 1
                        switch_tried.clear()
                        switch_blocked = False
                        next_action = now + 1.0
                        log("  λ 换宠候选耗尽，清空重试（第 %d 轮）" % switch_retry_cycle)
                    else:
                        switch_blocked = True
                        awaiting = False
                        log("  λ 换宠候选已尝试完，等待服务器结束战斗（不主动认输）")
                        next_action = now + 1.0

            # v1.6.4：连续攻击 0 伤害（被免疫/高防）→ 强制换宠破防，避免拖成异常局
            if (started and not surrendered and not switch_pending
                    and not switch_blocked and not stall_mode
                    and _force_switch_attack and now >= next_action):
                if _my_switch_locked:
                    log("  ⚑ 当前宠被禁换（瘫痪/凝滞），暂不主动换宠破防")
                    _force_switch_attack = False
                else:
                    _curz = _cur_act()
                    _benchz = [ct for ct in team
                               if ct != _curz and ct not in dead_pets
                               and (team_hp.get(ct) is None
                                    or (team_hp.get(ct) or 0) > 0)
                               and ct in getattr(self, "_pet_by_ct", {})]
                    if _benchz:
                        _tz = _pick_target(_curz)
                        if _tz:
                            switch_tried.add(_tz)
                            switch_target = _tz
                            switch_pending = True
                            switch_deadline = now + 6.0
                            awaiting = False
                            last_switch_turn = turn
                            _switch_is_forced = False
                            _mark_switch(); self.send(2407, _tz.to_bytes(4, "big"))
                            log("⚑ 连续攻击 0 伤害 → 换宠 %s 尝试破防"
                                % self.pet_name_by_ct(_tz))
                            next_action = now + 2.0
                    else:
                        _zcur_alive = bool(
                            _curz and _curz not in dead_pets
                            and (team_hp.get(_curz) is None
                                 or (team_hp.get(_curz) or 0) > 0))
                        _zpol = _zero_damage_policy(False, _zcur_alive)
                        if _zpol == "continue":
                            if not _zero_dmg_nobench_logged:
                                log("⚑ 连续攻击 0 伤害但无替补可用 → 继续使用当前宠作战"
                                    "（不异常收尾）")
                                _zero_dmg_nobench_logged = True
                        else:
                            _anomaly_abort("连续攻击 0 伤害且无可用替补/当前宠已阵亡",
                                           "anomaly_zero_damage")
                    _force_switch_attack = False

            # v1.9.20：连续零动作但存活且有替补 → 换替补，不直接认输
            if (started and not surrendered and not switch_pending
                    and not switch_blocked and not stall_mode
                    and _force_switch_zero_action and now >= next_action):
                if _my_switch_locked:
                    log("  ⚑ 当前宠被禁换（瘫痪/凝滞），暂不主动换宠")
                    _force_switch_zero_action = False
                    _za_pending_streak = 0
                else:
                    _curz = _cur_act()
                    _benchz = _bench_alive(_curz)
                    _tz = _pick_target(_curz) if _benchz else 0
                    if not _tz and _benchz:
                        _tz = _benchz[0]
                    if _tz:
                        switch_tried.add(_tz)
                        switch_target = _tz
                        switch_pending = True
                        switch_deadline = now + 6.0
                        awaiting = False
                        last_switch_turn = turn
                        _switch_is_forced = False
                        _za_switches += 1
                        _za_log_streak = _za_pending_streak
                        _za_log_kind = _za_switch_kind
                        _mark_switch()
                        self.send(2407, _tz.to_bytes(4, "big"))
                        if _za_log_kind == "control":
                            log("⚑ 连续 %d 回合受控无法行动 → 换宠 %s（不认输，%d/%d）"
                                % (_za_log_streak, self.pet_name_by_ct(_tz),
                                   _za_switches, _za_switch_limit))
                        elif _za_log_kind == "stall":
                            log("⚑ 连续 %d 回合无有效进展 → 换宠 %s（不认输，%d/%d）"
                                % (_za_log_streak, self.pet_name_by_ct(_tz),
                                   _za_switches, _za_switch_limit))
                        else:
                            log("⚑ 连续 %d 次技能未生效 → 换宠 %s（不认输，%d/%d）"
                                % (_za_log_streak, self.pet_name_by_ct(_tz),
                                   _za_switches, _za_switch_limit))
                        next_action = now + 2.0
                    else:
                        _force_switch_zero_action = False
                        _za_pending_streak = 0
                        _anomaly_abort("连续技能未生效且无可用替补/当前宠已阵亡",
                                       "anomaly_zero_action")
                    _force_switch_zero_action = False
                    _za_pending_streak = 0

            # 低血量主动换宠（保留核心宠：核心阈值更高）
            if (not switch_pending and not surrendered and not switch_blocked
                    and not awaiting and not must_switch and not bp_mismatch
                    and not _my_switch_locked):
                _act0 = _cur_act()
                _hp_now0 = {}
                try:
                    _hp_now0 = getattr(fsm.state, "hp", {}) or {}
                except Exception:
                    _hp_now0 = {}
                _h0 = _hp_now0.get(_act0) if _act0 else None
                _m0 = pet_hp_max.get(_act0) if _act0 else 0
                if (_act0 and not _health.degraded(_act0) and _act0 not in dead_pets and _h0 is not None
                        and _h0 > 0 and _m0 and _m0 > 0
                        and turn - last_switch_turn >= 4
                        and turn - switch_done_turn >= 2
                        and now >= next_action):
                    _ratio0 = (_h0 or 0) / float(_m0)
                    _thr0 = low_hp_core if _act0 == core_pet else low_hp_ratio
                    _i_slower = False
                    try:
                        # v1.4.8 + AI Phase A：优先局内同先制实测，再真实速度 + 样本判断先手
                        _leS = _live_speed_edge.get((int(_act0), int(_opp_ct_cur or 0)))
                        if _leS:
                            _i_slower = (_leS < 0)
                        else:
                            _real_spd = (getattr(self, "_pet_speed", {}) or {}).get(int(_act0))
                            if _real_spd and opp_species_cur:
                                import speed_data as _SDs
                                _eS, _ = _SDs.speed_edge(int(_real_spd), int(opp_species_cur))
                                _i_slower = (_eS < 0)
                            elif _pol and opp_species_cur:
                                _my_spd = ((_pol.monsters.get(
                                    ((getattr(self, "_pet_by_ct", {}).get(_act0) or {}).get("id")) or 0)
                                    or {}).get("spe") or 0)
                                _opp_spd = ((_pol.monsters.get(int(opp_species_cur)) or {}).get("spe") or 0)
                                if _opp_spd > _my_spd:
                                    _i_slower = True
                    except Exception:              # noqa: BLE001
                        _i_slower = False
                    _ttk_worse = False
                    try:
                        if _pol and opp_species_cur and opp_hp_cur and opp_max_hp:
                            _oa_t = _pol.attr_of(opp_species_cur)
                            _ma_t = _pol.attr_of(
                                (getattr(self, "_pet_by_ct", {}).get(_act0) or {}).get("id") or 0)
                            _me_dmg = max(1.0, 150.0 * _pol.factor(_ma_t, _oa_t) * dmg_scale * 0.8)
                            _in_dmg = max(1.0, 150.0 * _pol.factor(_oa_t, _ma_t) * dmg_scale * 0.8)
                            _ttk_me = float(opp_hp_cur) / _me_dmg
                            _ttk_opp = float(_h0 or 0) / _in_dmg
                            if _ttk_me > _ttk_opp * 1.35:
                                _ttk_worse = True
                    except Exception:              # noqa: BLE001
                        _ttk_worse = False
                    _lethal_risk = False
                    try:
                        if _pol and opp_species_cur:
                            _oa0 = _pol.attr_of(opp_species_cur)
                            _ma0 = _pol.attr_of(
                                (getattr(self, "_pet_by_ct", {}).get(_act0) or {}).get("id") or 0)
                            _inc0 = 150.0 * _pol.factor(_oa0, _ma0) * dmg_scale
                            _risk_mul = 1.0 if _i_slower else 1.15
                            if (_h0 or 0) <= _inc0 * _risk_mul:
                                _lethal_risk = True
                    except Exception:              # noqa: BLE001
                        _lethal_risk = False
                    _mkt_bad = False
                    try:
                        if _pol and opp_species_cur:
                            _oa_s = _pol.attr_of(opp_species_cur)
                            _ma_s = _pol.attr_of(
                                (getattr(self, "_pet_by_ct", {}).get(_act0) or {}).get("id") or 0)
                            _my_out = _pol.factor(_ma_s, _oa_s)
                            _their_out = _pol.factor(_oa_s, _ma_s)
                            if _my_out < 0.85 or _their_out >= 1.5:
                                _mkt_bad = True
                    except Exception:              # noqa: BLE001
                        _mkt_bad = False
                    # v1.4.8 联防/换手 AI：比较留场分 vs 换人分（保守触发）
                    _ai_res = None
                    _ai_switch = False
                    try:
                        if _ai_on and _pol and opp_species_cur and _act0:
                            _bench_ai = [getattr(self, "_pet_by_ct", {})[x]
                                         for x in team
                                         if x != _act0 and x not in dead_pets
                                         and (_hp_now0.get(x) is None
                                              or (_hp_now0.get(x) or 0) > 0)
                                         and x in getattr(self, "_pet_by_ct", {})]
                            _ai_hp_map = {}
                            try:
                                for _x in team:
                                    _xm = (pet_hp_max.get(_x)
                                           or pet_maxhp.get(_x) or 0)
                                    _xc = _hp_now0.get(_x)
                                    if _xm and _xc is not None:
                                        _ai_hp_map[_x] = max(
                                            0.0, min(1.0, float(_xc) / float(_xm)))
                            except Exception:      # noqa: BLE001
                                _ai_hp_map = {}
                            _opp_hp_r = 1.0
                            try:
                                if opp_hp_cur is not None and opp_max_hp:
                                    _opp_hp_r = max(0.0, min(
                                        1.0, float(opp_hp_cur) / float(opp_max_hp)))
                            except Exception:      # noqa: BLE001
                                _opp_hp_r = 1.0
                            _ai_res = _pol.evaluate_switch(
                                _bench_ai,
                                getattr(self, "_pet_by_ct", {}).get(_act0),
                                opp_species_cur,
                                speeds=getattr(self, "_pet_speed", None),
                                exclude=(_act0,),
                                hp_map=_ai_hp_map,
                                core_ct=core_pet,
                                active_hp_ratio=_ratio0,
                                opp_hp_ratio=_opp_hp_r,
                                opp_switch_pred=_opp_switch_prediction())
                            if (_ai_res and _ai_res.get("best_ct")):
                                _stay_v = max(1.0, float(_ai_res.get("stay") or 0))
                                _val_v = float(_ai_res.get("value") or 0)
                                # AI Phase A（离线 51 局 6v6 校准）：仅在真实劣势（逆属性或 TTK 落后）且
                                # 血量 <78% 时适度放宽至 max(16, 0.16*stay)，避免无劣势高频乱换
                                _base_thr = max(12.0, _ai_thr - 2.0) if _ai_thr >= 18.0 else _ai_thr
                                _need_bad = max(_base_thr, 0.16 * _stay_v)
                                if (not _lethal_risk and (_mkt_bad or _ttk_worse)
                                        and _ratio0 < 0.78 and _val_v >= _need_bad):
                                    _ai_switch = True
                    except Exception:              # noqa: BLE001
                        _ai_res = None
                    try:                           # v1.5.0 遥测：AI 换人评估/建议
                        if _ai_res is not None and self._telem is not None:
                            self._telem["switch_eval"] += 1
                            if _ai_switch:
                                self._telem["switch_signal"] += 1
                    except Exception:              # noqa: BLE001
                        pass
                    if ((_ratio0 < _thr0 and _mkt_bad)
                            or (_lethal_risk and _ratio0 < 0.55)
                            or (_ttk_worse and _ratio0 < 0.55)
                            or _ai_switch):
                        _bench0 = [ct for ct in team
                                   if ct != _act0 and ct not in dead_pets
                                   and (_hp_now0.get(ct) is None or (_hp_now0.get(ct) or 0) > 0)]
                        if _bench0:
                            target = 0
                            if (_ai_switch and _ai_res
                                    and int(_ai_res.get("best_ct") or 0) in _bench0):
                                target = int(_ai_res.get("best_ct") or 0)
                            if not target:
                                target = _pick_target(_act0)
                            if target:
                                switch_tried.add(target)
                                switch_target = target
                                switch_pending = True
                                switch_deadline = now + 6.0
                                awaiting = False
                                last_switch_turn = turn
                                _switch_is_forced = False
                                _mark_switch(); self.send(2407, target.to_bytes(4, "big"))
                                if _ai_switch and _ai_res:
                                    _why_txt = "AI联防 留%.0f<换%.0f" % (
                                        float(_ai_res.get("stay") or 0),
                                        float(_ai_res.get("best_score") or 0))
                                else:
                                    _why_txt = "低血量"
                                log("  ⚑ %s主动换宠 → %s（当前 %s HP %d/%d，%s）"
                                    % (_why_txt, self.pet_name_by_ct(target),
                                       self.pet_name_by_ct(_act0), _h0 or 0, _m0,
                                       "核心宠" if _act0 == core_pet else "普通宠"))
                                try:           # v1.5.0 遥测：AI 建议是否被执行
                                    if _ai_switch and self._telem is not None:
                                        self._telem["switch_applied"] += 1
                                except Exception:      # noqa: BLE001
                                    pass
                                next_action = now + 2.0

            # Skill retries are owned by SettlementWatch. A second timer must
            # not enqueue an alternate skill or item for this action.
            _all_dead = bool(team) and all(ct in dead_pets for ct in team)
            # 主动换宠（劣势对局）：当前宠被对手属性明显克制时换下（默认关）
            try:
                if (os.environ.get("FLASH_MATCHUP_SWITCH", "1") == "1"
                        and started and not switch_pending and not surrendered
                        and not switch_blocked and not _all_dead and not bp_mismatch
                        and not stall_mode and not _my_switch_locked
                        and turn >= switch_guard_until
                        and last_skill_pet and opp_species_cur
                        and turn - last_switch_turn > 3):
                    _polP = self.policy
                    if _polP:
                        _pa = _polP.attr_of((getattr(self, "_pet_by_ct", {}).get(last_skill_pet) or {}).get("id") or 0)
                        _oa = _polP.attr_of(opp_species_cur)
                        _me_dmg = _polP._atk_best_dmg(
                            getattr(self, "_pet_by_ct", {}).get(last_skill_pet) or {}, _oa)
                        _th_dmg = 150.0 * _polP.factor(_oa, _pa)
                        _ratio = (_me_dmg + 1.0) / (_th_dmg + 1.0)
                        if _ratio < 0.75:
                            # Phase C: 前 2 回合主动对位换宠优先选用非核心替补，避免把压轴核心过早拉出来吃控
                            _cand = _pick_target(last_skill_pet, exclude_core=(turn <= 2))
                            if _cand and _cand != last_skill_pet:
                                _cp = getattr(self, "_pet_by_ct", {}).get(_cand) or {}
                                _cdmg = _polP._atk_best_dmg(_cp, _oa)
                                _cpa = _polP.attr_of(_cp.get("id") or 0)
                                _cth = 150.0 * _polP.factor(_oa, _cpa)
                                _cratio = (_cdmg + 1.0) / (_cth + 1.0)
                                if _cratio < 1.05 and turn <= 2:
                                    _cand2 = _pick_target(last_skill_pet, exclude_core=False)
                                    if _cand2 and _cand2 != _cand and _cand2 != last_skill_pet:
                                        _cp2 = getattr(self, "_pet_by_ct", {}).get(_cand2) or {}
                                        _cdmg2 = _polP._atk_best_dmg(_cp2, _oa)
                                        _cpa2 = _polP.attr_of(_cp2.get("id") or 0)
                                        _cth2 = 150.0 * _polP.factor(_oa, _cpa2)
                                        _cr2 = (_cdmg2 + 1.0) / (_cth2 + 1.0)
                                        if _cr2 > max(1.80, _ratio * 2.5):
                                            _cand, _cratio = _cand2, _cr2
                                if _cratio > max(1.30, _ratio * 1.5):
                                    switch_pending = True
                                    switch_target = _cand
                                    switch_deadline = now + 6.0
                                    awaiting = False
                                    last_switch_turn = turn
                                    _switch_is_forced = False
                                    _mark_switch(); self.send(2407, _cand.to_bytes(4, "big"))
                                    need_action = False
                                    log("  ⇄ 主动换宠 %s（对位伤害比 %.2f → %.2f）"
                                        % (self.pet_name_by_ct(_cand), _ratio, _cratio))
                                    next_action = now + 2.0
            except Exception:
                pass

            # v1.4.4：连续换宠 ≥3 次且一直没出手 → 停止换宠，强制技能兜底
            if (started and not surrendered and not switch_pending
                    and not awaiting and _switch_streak >= 3
                    and not stall_mode and not bp_mismatch):
                _ctf = server_act or last_skill_pet or (team[0] if team else 0)
                try:
                    _skf = _choose_skill(_ctf) if _ctf else 0
                except Exception:              # noqa: BLE001
                    _skf = 0
                if _ctf and _skf and _skf > 0:
                    try:
                        _send_skill(_ctf, _skf, "forced")
                        _use_skill(_ctf, _skf)
                        awaiting = True
                        last_action = now
                        last_skill_pet = _ctf
                        self._last_sent_skill = int(_skf)
                        _switch_streak = 0
                        switch_blocked = True
                        next_action = now + random.uniform(ACTION_MIN, ACTION_MAX)
                        log("⚑ 连续换宠 ≥3 次未出手 → 暂停换宠，强制技能 %s"
                            % (self.skill_name(_skf),))
                        try:
                            _streak_abort += 1
                            if _streak_abort >= 2:
                                _risk_abort("switch_streak")
                        except Exception:      # noqa: BLE001
                            pass
                    except OSError:
                        pass

            # 触发换宠：服务器要求换人 / 我方动作 6 秒无回执（疑似阵亡）
            _active_dead = bool(last_skill_pet and (
                team_hp.get(last_skill_pet) == 0 or last_skill_pet in dead_pets))
            if not _active_dead:
                switch_event_turn = -1
            _all_dead = bool(team) and all(ct in dead_pets for ct in team)
            # 注意：不能用“6 秒没有 2505”推断阵亡——对手可能还没出招。
            # 阵亡只认 2505 changehps / must_switch 权威信号。
            if (not switch_pending and not surrendered and not switch_blocked
                    and not stall_mode and switch_done_turn != turn
                    and (must_switch or _active_dead or server_act_dead)
                    and not _all_dead
                    and not bp_mismatch):
                if switch_event_turn != turn:
                    switch_event_turn = turn
                    switch_denied = 0
                target = _pick_target(_excl)
                if target:
                    switch_tried.add(target)
                    switch_target = target
                    switch_pending = True
                    switch_deadline = now + 6.0
                    awaiting = False
                    _switch_is_forced = True
                    _mark_switch(); self.send(2407, target.to_bytes(4, "big"))
                    if os.environ.get("FLASH_DEBUG_BATTLE") == "1" and self.policy:
                        try:
                            _oa = self.policy.attr_of(opp_species_cur)
                            _pa = self.policy.attr_of(
                                (getattr(self, "_pet_by_ct", {}).get(target) or {}).get("id") or 0)
                            log("  λ 换宠 → %s（我方 %s vs 对手 %s）"
                                % (self.pet_name_by_ct(target), _pa or "?", _oa or "?"))
                        except Exception:
                            pass
                    log("  λ 换宠 → %s" % self.pet_name_by_ct(target))
                    next_action = now + 2.0
                else:
                    if switch_retry_cycle < 1:
                        switch_retry_cycle += 1
                        switch_tried.clear()
                        switch_blocked = False
                        awaiting = False
                        next_action = now + 1.0
                        log("  λ 换宠候选耗尽，清空重试（第 %d 轮）" % switch_retry_cycle)
                    else:
                        switch_retry_cycle = max(switch_retry_cycle, 0) + 1
                        if switch_retry_cycle <= 3:
                            switch_tried.clear()
                            switch_blocked = False
                            awaiting = False
                            next_action = now + 2.0
                            log("  λ 无换宠目标 → 重试换宠（第 %d 轮）"
                                % switch_retry_cycle)
                        else:
                            # v1.3.0：服务器要求换宠时强制换宠；否则才出招兜底；全部节流
                            _nowf = time.time()
                            try:
                                _must_sw = bool(getattr(fsm.state, "must_switch", False))
                            except Exception:          # noqa: BLE001
                                _must_sw = False
                            _need_sw = (_must_sw or server_act_dead
                                        or not server_act)
                            if (_need_sw and _nowf - _fb_last_ts > 1.2
                                    and _fb_switch_tries < 3):
                                _pool = list(team)
                                for _x in (server_team or []):
                                    if _x not in _pool:
                                        _pool.append(_x)
                                _cands = [ct for ct in _pool
                                          if ct != server_act and ct not in dead_pets and not _out_of_pp(ct)
                                          and ct not in switch_tried
                                          and int(team_hp.get(ct) or 0) > 0]
                                if not _cands:
                                    _cands = [ct for ct in _pool
                                              if ct != server_act and ct not in dead_pets and not _out_of_pp(ct)
                                              and ct not in switch_tried]
                                if _cands:
                                    _fb_switch_tries += 1
                                    _fb_last_ts = _nowf
                                    switch_target = int(_cands[0])
                                    try:
                                        switch_tried.add(switch_target)
                                    except Exception:      # noqa: BLE001
                                        pass
                                    switch_pending = True
                                    switch_blocked = False
                                    awaiting = False
                                    next_action = _nowf + 2.0
                                    try:
                                        _switch_is_forced = True
                                        self.send(2407,
                                                  switch_target.to_bytes(4, "big"))
                                        log("⚑ 换宠无目标 → 强制换宠 %s（服务器要求换宠，%d/3）"
                                            % (self.pet_name_by_ct(switch_target),
                                               _fb_switch_tries))
                                    except OSError:
                                        switch_pending = False
                                else:
                                    switch_blocked = True
                                    log("  λ 多次无可用换宠目标，停止换宠（等待服务器结算）")
                                next_action = _nowf + 2.0
                            elif _fb_switch_tries >= 3 and _nowf - _fb_last_ts > 2.0:
                                # 多次强制换宠仍无响应 → 主动认输，避免拖到超时判负
                                _fb_last_ts = _nowf
                                surrendered = True
                                log("⚑ 换宠多次无响应 → 发送认输 2593（不中途退出），避免超时判负")
                                try:
                                    self._surrender_ts = time.time()
                                    self.send(2593, b"")
                                except OSError:
                                    pass
                                self.end_reason = "switch_stuck_surrender"
                                next_action = _nowf + 1.0
                            else:
                                _fb = server_act or (team[0] if team else 0)
                                _fbsk = _fallback_skill(_fb) if _fb else 0
                                if (_fb and _fbsk
                                        and _nowf - _fb_last_ts > 2.0):
                                    _fb_last_ts = _nowf
                                    try:
                                        _send_skill(_fb, _fbsk, "no_target")
                                        awaiting = True
                                        need_action = False
                                        action_ts = time.time()
                                        last_action = action_ts
                                        last_skill_pet = _fb
                                        _switch_since_send = False
                                        switch_blocked = False
                                        log("⚑ 换宠无目标 → 改用服务器当前宠 %s 技能 %s 出招（防超时）"
                                            % (self.pet_name_by_ct(_fb),
                                               self.skill_name(_fbsk)))
                                    except OSError:
                                        switch_blocked = True
                                else:
                                    switch_blocked = True
                                next_action = now + 2.0

            # v1.2.2 防冻结：换宠死循环/无目标导致长时间不发动作 → 强制当前宠出招
            if (started and not surrendered and switch_blocked and not awaiting
                    and not stall_mode and now - last_frame_ts < 30.0
                    and now >= next_action and now - last_action > 8.0
                    and now - _fb_last_ts > 2.0):
                _fb2 = server_act or (team[0] if team else 0)
                _sk2 = _fallback_skill(_fb2) if _fb2 else 0
                if _fb2 and _sk2:
                    try:
                        _send_skill(_fb2, _sk2, "stall")
                        awaiting = True
                        need_action = False
                        action_ts = time.time()
                        last_action = action_ts
                        _fb_last_ts = action_ts
                        last_skill_pet = _fb2
                        switch_blocked = False
                        next_action = now + 2.0
                        log("⚑ 防冻结：8 秒无动作 → 当前宠 %s 技能 %s 出招"
                            % (self.pet_name_by_ct(_fb2), self.skill_name(_sk2)))
                    except OSError:
                        pass

            # 安全计时：长时间无有效动作 → 停止动作等待服务器结束（不认输）
            if (started and not surrendered and need_action and safe_deadline_ts
                    and now > safe_deadline_ts):
                safe_deadline_ts = 0.0
                if not stall_mode:
                    stall_mode = True
                    switch_blocked = True
                    awaiting = False
                    _stall_end = now + 150.0
                    log("⚑ 长时间无有效动作：停止操作，等待本局结束（不认输）")

            # Item actions have no skill to resend. Preserve a bounded wait
            # without accidentally resending a skill from another turn.
            if (not surrendered and awaiting and not _watch.active and not switch_pending
                    and last_action and now - last_action > 30.0):
                _anomaly_abort("道具或换宠操作未确认", "action_unconfirmed")
                continue

            # 安全兜底：长时间完全没有收到任何服务器帧 → 等待服务器结束（不主动认输）
            if (not surrendered and not stall_mode and now - last_frame_ts > 75.0):
                if closed:
                    log("⚑ 连接已断开（战斗中断），不再发认输，交给守护进程重连")
                    self.end_reason = "disconnect"
                    return False
                # 先探测会话是否还活着：已死直接按断线处理（认输会导致会话被服务器关闭）
                try:
                    _alive = False
                    self.send(43706)
                    _endp = time.time() + 2.5
                    while time.time() < _endp:
                        _fr, _cl = self.read_frames(0.4)
                        for _c, _b in _fr:
                            if _c == 43706:
                                _alive = True
                            else:
                                self.pending.append((_c, _b))
                        if _alive or _cl:
                            break
                except OSError:
                    _alive = False
                if not _alive:
                    log("⚑ 40 秒无回包且会话探测无响应，按断线处理（不认输）")
                    self.end_reason = "disconnect"
                    return False
                stall_mode = True
                switch_blocked = True
                awaiting = False
                log("⚑ 对手/服务器长时间无响应：等待本局结束（不认输）")
                _stall_end = now + 150.0

            # v1.3.7：换宠不同步救援——卡住 8 秒就按服务器队伍找活宠/技能兜底
            if (started and not surrendered and switch_blocked and not awaiting
                    and not stall_mode and now - last_frame_ts < 90.0
                    and now - _rescue_last > 8.0):
                _rescue_last = now
                _pool = list(server_team or []) + [ct for ct in team
                                                  if ct not in (server_team or [])]
                _cands = [ct for ct in _pool
                          if ct != server_act and ct not in switch_tried and ct not in dead_pets and not _out_of_pp(ct)
                          and int(team_hp.get(ct) or 0) > 0]
                if _cands:
                    switch_target = int(_cands[0])
                    try:
                        switch_tried.add(switch_target)
                    except Exception:          # noqa: BLE001
                        pass
                    switch_pending = True
                    switch_blocked = False
                    awaiting = False
                    next_action = now + 2.0
                    try:
                        _switch_is_forced = True
                        self.send(2407, switch_target.to_bytes(4, "big"))
                        log("⚑ 换宠不同步 → 按服务器队伍换宠 %s（救援）"
                            % self.pet_name_by_ct(switch_target))
                        try:
                            _desync_cnt += 1
                            if _desync_cnt >= 4:
                                _risk_abort("switch_desync")
                        except Exception:      # noqa: BLE001
                            pass
                    except OSError:
                        switch_pending = False
                else:
                    _skr = _fallback_skill(server_act) if server_act else 0
                    if server_act and _skr:
                        try:
                            _send_skill(server_act, _skr, "rescue")
                            awaiting = True
                            need_action = False
                            action_ts = time.time()
                            last_action = action_ts
                            last_skill_pet = server_act
                            switch_blocked = False
                            next_action = now + 2.0
                            log("⚑ 换宠不同步 → 技能兜底 %s（救援）"
                                % self.skill_name(_skr))
                        except OSError:
                            pass

            # v1.3.7：单局超过 max_seconds → 主动认输，避免服务器超时判负
            _elapsed = now - t0
            if (started and not surrendered and _elapsed > float(max_seconds)
                    and not _cap_logged):
                _cap_logged = True
                log("⚑ 本局已 %.0f 秒（上限 %.0f 秒）→ 主动认输，避免超时判负"
                    % (_elapsed, float(max_seconds)))
                try:
                    self._surrender_ts = time.time()
                    self.send(2593, b"")
                    _sur_sent = True
                except OSError:
                    pass
                self.end_reason = "battle_time_cap"
                next_action = now + 2.0
            if (started and not surrendered and _elapsed > float(max_seconds) + 20.0):
                surrendered = True
                self.end_reason = "battle_time_cap"
                return False

            # 停滞模式：不再发任何动作，等待服务器结束（避免 reason=2 连锁）
            if started and stall_mode and not surrendered:
                _lim = _stall_end or (last_frame_ts + 60.0)
                if now > _lim:
                    surrendered = True
                    log("⚑ 长时间无服务器帧 → 发送认输 2593，等待 2506（不中途退出）")
                    try:
                        self._surrender_ts = time.time()
                        self.send(2593, b"")
                    except OSError:
                        pass
                    self.end_reason = "stall"
                    next_action = now + 2.0
                else:
                    next_action = now + 3.0

            # BP 未采纳：本局已无法正常操作，停止发任何动作，仅等待服务器结束
            if started and bp_mismatch and not surrendered:
                if now - last_frame_ts > 45.0:
                    log("⚑ BP 未采纳且 45 秒无服务器帧，结束本局（不认输）")
                    self.end_reason = "bp_mismatch"
                    return False
                next_action = now + 3.0

            # 出招：只在没有待确认换宠、没有等待回执时发
            _dead_active_block = bool(
                (last_skill_pet and last_skill_pet in dead_pets and switch_blocked)
                or server_act_dead)
            if (not switch_pending and not surrendered and not awaiting
                    and not _all_dead and not _dead_active_block
                    and not (last_skill_pet and last_skill_pet in dead_pets)
                    and not bp_mismatch and not stall_mode
                    and now >= next_action):
                ct = _cur_act() or (team[0] if team else 0)
                # v1.0.96：以服务器 2505 上报的当前宠为准（防止动作发错宠物被丢）
                if (server_act and ct != server_act and server_act in team
                        and server_act not in dead_pets
                        and int(team_hp.get(server_act) or 1) > 0):
                    log("  ⚑ 当前宠校正：客户端 %s → 服务器 %s"
                        % (self.pet_name_by_ct(ct), self.pet_name_by_ct(server_act)))
                    last_skill_pet = server_act
                    ct = server_act
                sk = _choose_skill(ct)
                # v1.0.64：脚本动作（切走 / 道具）
                if sk in (-1, -2):
                    _actS = _script_state.get("action")
                    _script_state["action"] = None
                    if sk == -1 and _actS and _actS[0] == "switch":
                        _tgtS = _actS[1]
                        switch_pending = True
                        switch_target = _tgtS
                        switch_deadline = now + 6.0
                        awaiting = False
                        last_switch_turn = turn
                        switch_tried.add(_tgtS)
                        try:
                            _switch_is_forced = False
                            _mark_switch(); self.send(2407, _tgtS.to_bytes(4, "big"))
                        except OSError:
                            pass
                        log("  📜 脚本切走 → %s" % self.pet_name_by_ct(_tgtS))
                        next_action = now + 2.0
                        continue
                    if sk == -2:
                        _kindS = (_actS[1] if _actS else "hp")
                        try:
                            _iidS = int(os.environ.get(
                                "FLASH_ITEM_HP" if _kindS == "hp"
                                else "FLASH_ITEM_PP", "299567"))
                        except ValueError:
                            _iidS = 299567
                        try:
                            self.send(2406, ct.to_bytes(4, "big")
                                      + _iidS.to_bytes(4, "big")
                                      + b"\x00\x00\x00\x00")
                            time.sleep(0.06)
                            self.send(42399, (1).to_bytes(4, "big")
                                      + _iidS.to_bytes(4, "big"))
                        except OSError:
                            pass
                        item_uses += 1
                        last_action = now
                        awaiting = True
                        next_action = now + 3.0
                        log("  📜 脚本道具(%s) → 2406 0x%08X（%s）"
                            % (_kindS, _iidS, self.pet_name_by_ct(ct)))
                        continue
                if not sk:
                    sk = _fallback_skill(ct)
                    try:
                        _pd = []
                        for _c2 in team:
                            _p2 = (getattr(self, "_pet_by_ct", {}) or {}).get(_c2) or {}
                            _pd.append("%s:技能%s"
                                       % (self.pet_name_by_ct(_c2),
                                          [self.skill_name(s) for s in
                                           (_p2.get("skills") or []) if s]))
                        log("⚑ 选技为空（%s）→ 无可用技能，不发送 0000；诊断 pets=%d team=%s %s"
                            % (self.pet_name_by_ct(ct),
                               len(getattr(self, "pets", []) or []),
                               [self.pet_name_by_ct(x) for x in team], "; ".join(_pd)))
                        try:
                            _lst2 = _rank_for(ct) or []
                            _p2 = (getattr(self, "_pet_by_ct", {}) or {}).get(ct) or {}
                            _pvm = getattr(self.policy, "moves", {}) or {}
                            _used2, _left2 = {}, {}
                            for _sid2 in (_p2.get("skills") or []):
                                _si = int(_sid2 or 0)
                                if not _si:
                                    continue
                                _mv2 = _pvm.get(_si) or {}
                                _lim2 = int(_mv2.get("pp") or 0)
                                _u2 = int(pp_used.get((ct, _si), 0))
                                _used2[self.skill_name(_si)] = _u2
                                _left2[self.skill_name(_si)] = (max(0, _lim2 - _u2)
                                                               if _lim2 else "?")
                            _bad2 = [self.skill_name(_s) for (_c4, _s) in bad_pet_skills
                                     if _c4 == ct]
                            log("  [选技] ranked_empty rank=%s bad=%s used=%s left=%s "
                                "exhausted=%s"
                                % ([self.skill_name(_a) for _a, _b, _c in _lst2],
                                   _bad2, _used2, _left2, bool(_out_of_pp(ct))))
                        except Exception:          # noqa: BLE001
                            pass
                    except Exception:              # noqa: BLE001
                        pass
                if not sk:
                    # 长局保护：本宠 PP 耗尽时优先换替补继续打，全部无替补才认输
                    _cur0 = _cur_act() or (team[0] if team else 0)
                    if _cur0:
                        _no_skill_pets.add(_cur0)
                    _bench = [x for x in team
                              if x and x != _cur0 and x not in dead_pets
                              and _has_usable_skill(x)
                              and (team_hp.get(x) is None or (team_hp.get(x) or 0) > 0)]
                    if _bench and not switch_blocked and not _my_switch_locked:
                        _tgt = _pick_target(_cur0)
                        if _tgt:
                            switch_tried.add(_tgt)
                            switch_pending = True
                            switch_target = _tgt
                            switch_deadline = time.time() + 6.0
                            awaiting = False
                            last_switch_turn = turn
                            if _cur0:
                                switch_out_turn[_cur0] = turn
                            try:
                                _switch_is_forced = True
                                _mark_switch(); self.send(2407, _tgt.to_bytes(4, "big"))
                            except OSError:
                                pass
                            log("⚑ 本宠可用技能耗尽（PP/不可用）→ 换替补 %s 继续（长局保护）"
                                % self.pet_name_by_ct(_tgt))
                            continue
                    if _out_of_pp(ct):
                        _anomaly_abort("服务端技能次数耗尽且没有可用替补", "no_skill_available")
                        continue
                    surrendered = True
                    awaiting = False
                    log("⚑ 无任何可用技能，发送认输 2593（不中途退出，避免空发被判操作超时）")
                    try:
                        self._surrender_ts = time.time()
                        self.send(2593, b"")
                    except OSError:
                        pass
                    self.end_reason = "no_skill_available"
                    time.sleep(1.0)
                    return False
                if os.environ.get("FLASH_DEBUG_BATTLE") == "1" and self.policy and sk:
                    try:
                        _mv = self.policy.moves.get(int(sk)) or {}
                        if opp_species_cur:
                            log("  [策略] 技能 %s 对 %s 克制 %.2f"
                                % (self.skill_name(sk),
                                   self.policy.attr_of(opp_species_cur),
                                   self.policy.factor(_mv.get("type_name") or "",
                                                      self.policy.attr_of(opp_species_cur))))
                    except Exception:
                        pass
                try:
                    if (not matchup_logged and _pol and opp_species_cur
                            and getattr(_pol, "matchup_threats", None)
                            and int(opp_species_cur) in _pol.matchup_threats):
                        _mv9 = (_pol.moves.get(int(sk)) or {})
                        if (_mv9.get("power") or 0) > 0:
                            matchup_logged = True
                            _f9 = _pol.factor(_mv9.get("type_name") or "",
                                              _pol.attr_of(opp_species_cur))
                            log("⚑ 对战记忆生效：对手 %s 历史难打 → 优先技能 %s 倍率%.2f"
                                % (self.opp_name_by_ct(
                                    next((c for c, s in opp_species.items()
                                          if s == opp_species_cur), 0)),
                                   self.skill_name(sk), _f9))
                except Exception:                  # noqa: BLE001
                    pass
                _dump_frame("C2S_2405", sk.to_bytes(4, "big"))
                self._tl_send = (time.time(), int(sk), int(ct))
                if os.environ.get("FLASH_DEBUG_BATTLE") == "1":
                    log("  [时间线] 发招 技能=%s 宠物=%s t=%.1f"
                        % (self.skill_name(sk), self.pet_name_by_ct(ct), time.time()))
                _send_skill(ct, sk, "normal")
                _switch_since_send = False
                action_ts = time.time()
                need_action = False
                self._last_sent_skill = sk
                try:
                    _zmv = (self.policy.moves.get(int(sk)) or {}) if self.policy else {}
                    if int(_zmv.get("power") or 0) > 0 and opp_hp_cur is not None:
                        _zero_check = (ct, int(sk), int(opp_hp_cur), opp_species_cur)
                    else:
                        _zero_check = None
                except Exception:                  # noqa: BLE001
                    _zero_check = None
                _use_skill(ct, sk)
                awaiting = True
                last_action = now
                last_skill_pet = ct
                log("  → 出招 2405 技能=%s（宠物=%s 回合=%d）"
                    % (self.skill_name(sk), self.pet_name_by_ct(ct), turn))
                next_action = now + random.uniform(ACTION_MIN, ACTION_MAX)

        _watch.finish(time.monotonic(), "timeout")
        _tel("error", "battle", "timeout", turns=turn, started=started,
             max_seconds=max_seconds)
        log("战斗观察结束（未收到 2506）turns=%d started=%s" % (turn, started))
        self.need_surrender = bool(started and not surrendered)
        if not getattr(self, "_anomaly_stop", False) and not getattr(self, "_risk_stop", False):
            self.end_reason = "timeout"
        return False


def dry_run(uid=916411792):
    """自检模式：只登录+读世界数据（不碰巅峰，零禁赛风险）。"""
    bot = FlashBot(uid, 2, 11)
    bot.connect()
    frames, closed = bot.read_frames(3.0)
    log("init 推送 %d 帧: %s" % (len(frames), [(c, len(b)) for c, b in frames][:12]))
    bot.send(43706)
    time.sleep(0.2)
    bot.send(2303, bytes.fromhex("00000000000003e8"))
    time.sleep(0.2)
    bot.send(4047)
    time.sleep(0.2)
    bot.send(46046, bytes.fromhex("0000000100000cea"))
    frames, closed = bot.read_frames(6.0)
    bag = None
    for c, b in frames:
        if c == 43706:
            bag = b
    log("世界数据回帧 %d 帧，43706 背包长度=%s" % (len(frames), len(bag) if bag else "无"))
    if bag:
        try:
            fsm = BattleFSM(uid)
            fsm.on_frame("S", 43706, bag)
            pets = getattr(fsm.state, "my_pets", {}) or {}
            log("背包解析：%d 只精灵" % len(pets))
            for ct, info in list(pets.items())[:5]:
                sk = info.get("skills") if isinstance(info, dict) else None
                log("  %s 技能=%s" % (self.pet_name_by_ct(ct),
                                      [self.skill_name(s) for s in (sk or [])[:4]] if sk else "?"))
        except Exception as e:
            log("背包解析异常: %r" % (str(e)[:80],))
    try:
        bot.sess.sock.shutdown(2)
    except OSError:
        pass
    try:
        bot.sess.sock.close()
    except OSError:
        pass
    log("自检完成（正常）")
    return 0


def check_unban(uid=926097051):
    """轻量解禁探测(3v3)：预热面板后发一次 45137，看回执是否 4 字节。"""
    bot = FlashBot(uid, 1, 1)
    bot.connect()
    bot.read_frames(2.0)
    for c, b in WARMUP:
        bot.send(c, b)
        time.sleep(0.1)
    bot.read_frames(1.5)
    bot.send(45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
    got = bot.wait_for(lambda c, b: c == 45137, 12.0, "45137")
    unlocked = got[0] == 45137 and len(got[1]) == 4
    log("解禁探测：45137 回执 → %s"
        % ("已解禁 ✅" if unlocked else "仍被限制 ❌"))
    try:
        bot.sess.sock.shutdown(2)
    except OSError:
        pass
    try:
        bot.sess.sock.close()
    except OSError:
        pass
    return 0 if unlocked else 9


def tel_selftest():
    """FLASH_TEL_SELFTEST=1 离线自检：不联网，只验证埋点接线与 JSONL 结构。

    1. 把 telemetry 输出目录重定向到 work\\tel_client\\flash_tel_test\\（v1 改模块
       OUT_DIR；v2 另外支持 Tel(out_dir=...) 构造参数）；
    2. 构造 Tel，emit 与真实接入点一致的一组事件（stage/snapshot/decision/
       cmd_sent/cmd_recv/banned_suspect/error/match_end/safe_abort）；
    3. close 后逐行解析 JSONL，断言关键事件与字段；全部通过打印 TEL SELFTEST PASS。
    """
    import glob
    import importlib
    import inspect

    global _TEL, _TEL_LIB

    lib = _TEL_LIB
    if lib is None:                              # 顶部 import 失败时再试一次
        try:
            lib = importlib.import_module("telemetry")
        except Exception as e:                   # noqa: BLE001
            print("TEL SELFTEST FAIL: import telemetry 失败: %r" % (e,))
            return 1
        _TEL_LIB = lib

    out_dir = TEL_SELFTEST_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        print("TEL SELFTEST FAIL: 创建自检输出目录失败: %r" % (e,))
        return 1

    session = "flash_tel_selftest_%d" % os.getpid()
    old_out_dir = getattr(lib, "OUT_DIR", None)
    tel = None
    try:
        # 输出目录重定向：v1 用模块级 OUT_DIR；v2 另外支持 Tel(out_dir=...) 构造参数
        if old_out_dir is not None:
            lib.OUT_DIR = out_dir
        kw = {"session": session, "level": getattr(lib, "INFO", "INFO")}
        try:
            params = inspect.signature(lib.Tel.__init__).parameters
            if "out_dir" in params:
                kw["out_dir"] = out_dir
            if "console" in params:
                kw["console"] = False             # 自检只保留断言输出
        except Exception:                        # noqa: BLE001
            pass
        try:
            tel = lib.Tel(**kw)
        except TypeError:                        # 极老版本不接受额外关键字
            tel = lib.Tel(session=session)
        _TEL = tel
        path = getattr(tel, "path", "") or ""
        if not path or os.path.dirname(os.path.abspath(path)) != os.path.abspath(out_dir):
            print("TEL SELFTEST FAIL: 输出目录重定向失败 path=%r 期望=%r"
                  % (path, out_dir))
            return 1
        print("JSONL 输出: %s" % path)

        fails = []

        def check(name, cond, detail=""):
            print("[%s] %s%s" % ("PASS" if cond else "FAIL", name,
                                 ("  " + str(detail)) if detail else ""))
            if not cond:
                fails.append(name)

        # ---- 与真实接入点一致的埋点序列（stage 全部经 _tel_stage 产生）----
        for _st in ("login.token", "login.gateway", "login.game_login",
                    "peak.enter", "match.search", "bp.bp", "battle.battle"):
            with _tel_stage(_st):
                pass
        _tel("event", "login", "init_ok", init_bytes=8192, pets=6,
             server="selftest:1278")
        _tel("cmd_sent", 45137, "000000010000000b", 8)
        _tel("cmd_recv", 45137, 4, latency_ms=18.6)
        _tel("event", "peak", "45137_ack", attempt=1, latency_ms=18.6,
             body="00000001")
        _tel("cmd_sent", 45139, "000000010000000200000000", 12)
        _tel("cmd_recv", 45141, 8, latency_ms=620.4)
        _tel("event", "match", "match_found", mode=2, opp_uid="0A1B2C3D",
             latency_ms=620.4)
        _tel("decision",
             {"mode": 2, "opp": "0A1B2C3D", "opp_pets": 6, "my_pets": 6},
             {"bans": ["0A000001", "0A000002", "0A000003"],
              "picks": ["0B000001", "0B000002", "0B000003"]},
             "bp_v1")
        _tel("snapshot", {"phase": "match_start", "turn": 0,
                          "team": ["0B000001", "0B000002", "0B000003"],
                          "opp": "0A1B2C3D", "mode": 2})
        _tel("snapshot", {"phase": "fighting", "turn": 1,
                          "my_active": "0B000001", "opp_active": "0A1B2C3D",
                          "hp": {"0B000001": 812}, "must_switch": False,
                          "alive_self": 3})
        _tel("decision",
             {"turn": 1, "my_active": "0B000001", "hp": {"0B000001": 812},
              "team_alive": ["0B000001", "0B000002", "0B000003"],
              "must_switch": False},
             {"cmd": 2405, "skill": "1387", "pet": "0B000001"},
             "skill_fallback")
        _tel("cmd_sent", 2405, "00001387", 4)
        _tel("cmd_recv", 2405, 4, latency_ms=35.2)
        _tel("decision",
             {"turn": 2, "must_switch": True, "my_active": "0B000001",
              "alive": ["0B000002", "0B000003"]},
             {"cmd": 2407, "switch_to": "0B000002"},
             "switch_fallback")
        _tel("event", "battle", "match_end", won=True, roundNum=2, rounds=2,
             duration=41.7)
        _tel("error", "battle", "timeout", turns=23, started=True,
             max_seconds=240.0)
        _tel("banned_suspect", "系统消息:禁赛", 88)
        _tel("error", "abort", "safe_abort", in_battle=False, queued=True,
             reason="selftest")

        # ---- 降级验证：埋点方法抛异常时 helper/stage 必须吞掉，绝不穿透业务 ----
        class _BadStageCM:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                raise OSError("selftest: stage 写入失败")

        class _BrokenTel:
            def event(self, *a, **k):
                raise OSError("selftest: disk full")

            error = snapshot = decision = cmd_sent = cmd_recv = banned_suspect = event

            def stage(self, name):
                return _BadStageCM()

            def summary(self):
                raise OSError("selftest: disk full")

            def close(self):
                raise OSError("selftest: disk full")

        _saved = _TEL
        _TEL = _BrokenTel()
        _degrade_ok = True
        try:
            _tel("event", "x", "y")
            _tel("snapshot", {"a": 1})
            _tel("decision", {}, {}, "r")
            _tel("banned_suspect", "x", 1)
            with _tel_stage("broken.stage"):
                pass
            _tel_close()
        except Exception:                        # noqa: BLE001
            _degrade_ok = False
        finally:
            _TEL = _saved
        check("埋点异常降级为无操作（不穿透业务）", _degrade_ok)

        _tel_close()                             # 真实实例收尾：summary + close

        # ---- 解析 JSONL 断言 ----
        files = glob.glob(os.path.join(out_dir, "session_*%s*.jsonl" % session))
        if not files:
            print("TEL SELFTEST FAIL: 未找到自检 JSONL（目录=%s）" % out_dir)
            return 1
        path = max(files, key=os.path.getmtime)
        recs = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        recs.append(json.loads(line))
        except Exception as e:                   # noqa: BLE001
            print("TEL SELFTEST FAIL: JSONL 解析失败: %r" % (e,))
            return 1

        def _find(stage, event, pred=None):
            for r in recs:
                if r.get("stage") != stage or r.get("event") != event:
                    continue
                if pred is None or pred(r.get("data") or {}):
                    return r
            return None

        check("session_start 事件", _find("sys", "session_start") is not None)
        for _st in ("login.token", "login.gateway", "login.game_login",
                    "peak.enter", "match.search", "bp.bp", "battle.battle"):
            _r = _find(_st, "stage_ok")
            _d = (_r.get("data") or {}) if _r else {}
            check("stage %s stage_ok + duration_ms" % _st,
                  isinstance(_d.get("duration_ms"), (int, float)),
                  _d.get("duration_ms", "缺事件"))
        _r = _find("login", "init_ok")
        _d = (_r.get("data") or {}) if _r else {}
        check("login.init_ok init_bytes/pets",
              _d.get("init_bytes") == 8192 and _d.get("pets") == 6)
        _r = _find("peak", "45137_ack")
        _d = (_r.get("data") or {}) if _r else {}
        check("peak.45137_ack latency_ms/body",
              _d.get("latency_ms") is not None and _d.get("body") == "00000001")
        _r = _find("match", "match_found")
        _d = (_r.get("data") or {}) if _r else {}
        check("match.match_found mode/opp_uid/latency_ms",
              _d.get("mode") == 2 and _d.get("opp_uid") == "0A1B2C3D"
              and _d.get("latency_ms") is not None)
        _r = _find("script", "decision", lambda d: d.get("rule") == "bp_v1")
        _d = (_r.get("data") or {}) if _r else {}
        _in, _out = _d.get("inputs") or {}, _d.get("outputs") or {}
        check("BP decision rule=bp_v1 bans/picks",
              _in.get("mode") == 2 and len(_out.get("bans") or []) == 3
              and len(_out.get("picks") or []) == 3)
        _r = _find("state", "snapshot", lambda d: d.get("phase") == "match_start")
        check("2504 snapshot phase=match_start + team",
              _r is not None and len((_r.get("data") or {}).get("team") or []) == 3)
        _r = _find("state", "snapshot", lambda d: d.get("turn") == 1)
        _d = (_r.get("data") or {}) if _r else {}
        check("2505 snapshot turn/my_active/hp",
              bool(_d.get("my_active")) and isinstance(_d.get("hp"), dict))
        _r = _find("script", "decision",
                   lambda d: d.get("rule") == "skill_fallback")
        _d = (_r.get("data") or {}) if _r else {}
        check("2405 decision rule=skill_fallback skill",
              (_d.get("outputs") or {}).get("skill") == "1387")
        _r = _find("script", "decision",
                   lambda d: d.get("rule") == "switch_fallback")
        _d = (_r.get("data") or {}) if _r else {}
        check("2407 decision rule=switch_fallback switch_to",
              (_d.get("outputs") or {}).get("switch_to") == "0B000002")
        _r = _find("battle", "match_end")
        _d = (_r.get("data") or {}) if _r else {}
        check("2506 match_end won/roundNum/rounds/duration",
              _d.get("won") is True and _d.get("roundNum") == 2
              and _d.get("rounds") == 2 and _d.get("duration") is not None)
        _r = _find("battle", "timeout")
        check("超时 error(ERROR 级)", _r is not None and _r.get("level") == "ERROR")
        _r = _find("guard", "banned_suspect")
        _d = (_r.get("data") or {}) if _r else {}
        check("guard.banned_suspect reason(含 禁赛)",
              _r is not None and _r.get("level") == "ERROR"
              and "禁赛" in str(_d.get("reason")))
        _r = _find("abort", "safe_abort")
        check("abort.safe_abort reason",
              (_r.get("data") or {}).get("reason") == "selftest" if _r else False)
        check("net.cmd_sent 45137",
              _find("net", "cmd_sent", lambda d: d.get("cmd") == 45137) is not None)
        _r = _find("net", "cmd_recv", lambda d: d.get("cmd") == 45137)
        check("net.cmd_recv 45137 latency_ms",
              _r is not None
              and (_r.get("data") or {}).get("latency_ms") is not None)
        check("session_end 事件", _find("sys", "session_end") is not None)

        counts = {}
        for r in recs:
            k = "%s.%s" % (r.get("stage"), r.get("event"))
            counts[k] = counts.get(k, 0) + 1
        print("JSONL: %s（%d 行）" % (path, len(recs)))
        print("事件计数: %s" % json.dumps(counts, ensure_ascii=False, sort_keys=True))
        if fails:
            print("TEL SELFTEST FAIL: %d 项断言未通过: %s"
                  % (len(fails), "; ".join(fails)))
            return 1
        print("TEL SELFTEST PASS")
        return 0
    finally:
        _TEL = None
        if tel is not None:
            try:
                tel.close()
            except Exception:                    # noqa: BLE001
                pass
        if old_out_dir is not None:
            try:
                lib.OUT_DIR = old_out_dir
            except Exception:                    # noqa: BLE001
                pass


def self_check():
    """启动自检：BP 帧构造 / 2505 解析 / 策略数据库。返回 0=通过。"""
    fails = []

    def chk(name, cond, detail=""):
        if cond:
            log("[SELFCHECK] OK   %s %s" % (name, detail))
        else:
            log("[SELFCHECK] FAIL %s %s" % (name, detail))
            fails.append(name)

    # --- 1. BP 帧构造（3v3 禁2选3 / 6v6 禁3选6） ---
    try:
        opp = 0x11223344
        for mode, bans, need in ((1, 2, 3), (2, 3, 6)):
            ban_ids = [0x50000001 + i for i in range(bans)]
            picks = [0x60000001 + i for i in range(need)]
            s1 = B.pad8(1, mode, opp, *ban_ids)
            s2 = B.pad8(2, mode, opp, picks[0])
            s3 = B.pad8(3, mode, opp, *picks[1:])
            u1 = [B.u32(s1, i) for i in range(0, 32, 4)]
            u2 = [B.u32(s2, i) for i in range(0, 32, 4)]
            u3 = [B.u32(s3, i) for i in range(0, 32, 4)]
            cond = (len(s1) == len(s2) == len(s3) == 32
                    and u1[0] == 1 and u1[1] == mode and u1[2] == opp
                    and u1[3] == ban_ids[0]
                    and u2[0] == 2 and u2[3] == picks[0]
                    and u3[0] == 3 and u3[3] == picks[1])
            chk("BP帧 mode=%d" % mode, cond)
    except Exception as e:  # noqa: BLE001
        chk("BP帧构造", False, repr(str(e)[:60]))

    # --- 2. 2505 解析（用真实抓包帧，文件不存在则跳过） ---
    try:
        import json as _json
        _cap = _json.load(open(CP.resource("battle_3v3_frames.json"),
                               encoding="utf-8"))
        _sample = None
        for _f in _cap:
            if _f.get("dir") == "S2C" and _f.get("cmd") == 2505:
                _sample = bytes.fromhex(_f["hex"])[13:]
                break
        if _sample and _SEER_BATTLE:
            _d = _SEER_BATTLE.decode_use_skill_info(_sample)
            _segs = _d.get("segments") or []
            _ok = bool(_segs) and all(("petcatchtime" in x) for x in _segs)
            chk("2505解析", _ok, "segs=%d" % len(_segs))
        else:
            log("[SELFCHECK] SKIP 2505解析（样本/解析器缺失）")
    except Exception as e:  # noqa: BLE001
        chk("2505解析", False, repr(str(e)[:60]))

    # --- 3. 策略数据库 ---
    try:
        _pol = BPOL.get_policy()
        _moves = len(getattr(_pol, "moves", {}) or {})
        _mons = len(getattr(_pol, "monsters", {}) or {})
        _f = _pol.factor(_pol.attr_of(5000) or "神灵", "战斗")
        chk("策略库", _moves > 10000 and _mons > 1000 and _f > 0,
            "moves=%d monsters=%d factor=%.2f" % (_moves, _mons, _f))
    except Exception as e:  # noqa: BLE001
        chk("策略库", False, repr(str(e)[:60]))

    log("[SELFCHECK] 结果: %s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def _run_once():
    if os.environ.get("FLASH_SELFCHECK") == "1":
        return self_check()
    if os.environ.get("FLASH_TEL_SELFTEST") == "1":
        return tel_selftest()
    if os.environ.get("FLASH_DRY") == "1":
        dry_uid = int(os.environ.get("FLASH_UID", "916411792"))
        _tel_init("flash_bot_dry_%d" % dry_uid)
        try:
            return dry_run(dry_uid)
        finally:
            _tel_close()
    if os.environ.get("FLASH_CHECK_UNBAN") == "1":
        unban_uid = int(os.environ.get("FLASH_UID", "926097051"))
        _tel_init("flash_bot_unban_%d" % unban_uid)
        try:
            return check_unban(unban_uid)
        finally:
            _tel_close()
    if os.environ.get("FLASH_MATCH_PROBE") == "1":
        try:
            _probe_sec = float(os.environ.get("PROBE_MATCH_SEC", "30"))
        except ValueError:
            _probe_sec = 30.0
        _orig_match = FlashBot.match

        def _probe_match(self, timeout=90.0):
            return _orig_match(self, timeout=_probe_sec)

        FlashBot.match = _probe_match
    try:
        _sc = self_check()
        if _sc != 0:
            log("[SELFCHECK] 警告：自检未通过（继续运行，但请检查格式/数据）")
    except Exception as _e:  # noqa: BLE001
        log("[SELFCHECK] 自检异常（忽略）: %r" % (str(_e)[:80],))
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 926097051
    mode = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    field = int(sys.argv[3]) if len(sys.argv) > 3 else 11
    maxb = float(sys.argv[4]) if len(sys.argv) > 4 else (480.0 if mode == 2 else 240.0)
    _rounds_env = int(os.environ.get("FLASH_ROUNDS", "2") or 2)
    continuous = _rounds_env <= 0
    rounds = 1000000 if continuous else _rounds_env
    _tel_init("flash_bot_%d" % uid)              # 会话埋点；不可用时自动无操作
    if continuous:
        log("模式：持续连打（无限局，点击“请求停止”后打完当前局退出）")
    _tel("event", "session", "config", uid=uid, mode=mode, field=field,
         max_battle_seconds=maxb, rounds=rounds)
    try:
        _daily_max = int(os.environ.get("DAILY_MAX_MATCHES", "30"))
    except ValueError:
        _daily_max = 30
    if _daily_max > 0:
        _today = time.strftime("%Y-%m-%d")
        _cnt = 0
        try:
            with open(os.path.join(CP.WORK, "match_stats.jsonl"), encoding="utf-8") as _fh:
                for _line in _fh:
                    try:
                        _r = json.loads(_line)
                    except Exception:
                        continue
                    if str(_r.get("uid")) == str(uid) and str(_r.get("ts", "")).startswith(_today):
                        _cnt += 1
        except OSError:
            pass
        if _cnt >= _daily_max:
            log("[防封] 今日已打 %d 局（上限 %d），停止" % (_cnt, _daily_max))
            _tel_init("flash_bot_%d" % uid)
            try:
                _tel("error", "guard", "daily_limit", count=_cnt, max=_daily_max)
            finally:
                _tel_close()
            return 5
    bot = FlashBot(uid, mode, field)
    limiter = PeakRateLimiter()
    last_ok = False
    in_battle = False
    queued = False
    try:
        ok, why = limiter.check()
        if not ok:
            log("[频率限制] 暂不进巅峰：%s" % why)
            _tel("event", "rate", "limit_hit", reason=why)
            return 5
        _tel("event", "rate", "limit_ok", used=len(limiter.entries),
             max_per_hour=MAX_PER_HOUR)
        if not bot.enter_peak_fast():
            log("未拿到快会话，退出（不频繁重登）")
            _tel("error", "peak", "no_fast_session")
            return 1
        limiter.record()
        _tel("event", "rate", "record", used=len(limiter.entries),
             max_per_hour=MAX_PER_HOUR)
        log("[频率限制] 已记录本次进巅峰（近 1 小时 %d/%d 次）"
            % (len(limiter.entries), MAX_PER_HOUR))
        for rnd in range(rounds):
            if gui_stop_requested():
                log("收到停止请求（当前局已完成），退出连打")
                return 0
            bot.end_reason = "unknown"
            bot.stat_match = None
            bot.stat_rounds = 0
            bot.stat_won = None
            bot.stat_battle_sec = None
            if rnd:
                bot.stat_enter = None
            _tel("event", "session", "round_start", round=rnd + 1, rounds=rounds)
            if rnd != 0:
                ok2, why2 = limiter.check()
                if not ok2:
                    log("[频率限制] 停止连打：%s" % why2)
                    _tel("event", "rate", "limit_hit", reason=why2)
                    break
                limiter.record()
            if rnd != 0:
                try:
                    bot.pre_battle_heal()
                except Exception:                  # noqa: BLE001
                    pass
            m = bot.match() if rnd == 0 else bot.requeue()
            if getattr(bot, "_match_rejected", False):
                log("匹配被服务器拒绝，原因未确认，本次运行停止，不再重试")
                _tel("error", "session", "match_rejected_stop")
                bot.safe_abort(queued=False, reason="match_rejected")
                return 6
            if not m:
                if gui_stop_requested():
                    bot.safe_abort(queued=True, reason="user_stop")
                    return 0
                if os.environ.get("MATCH_CANCEL_ON_TIMEOUT", "0") == "1":
                    log("第 %d 局匹配失败（发送取消匹配后退出）" % (rnd + 1))
                    _tel("error", "session", "round_fail", round=rnd + 1,
                         reason="match_timeout")
                    bot.safe_abort(queued=True, reason="match_timeout")
                else:
                    log("第 %d 局匹配失败（不取消匹配直接断开，避免匹配冷却）" % (rnd + 1))
                    _tel("error", "session", "round_fail", round=rnd + 1,
                         reason="match_timeout_nocancel")
                    bot.safe_abort(queued=False, reason="match_timeout")
                return 2
            queued = True
            mode2, opp = m
            if not opp or opp == bot.uid:   # 允许小 uid（如 00C1EB1E），只排除 0 和自己
                log("第 %d 局对手信息无效(opp=%08X)，安全退出" % (rnd + 1, opp or 0))
                _tel("error", "session", "round_fail", round=rnd + 1,
                     reason="bad_match", opp=_tel_hex(opp or 0))
                bot.safe_abort(queued=True, reason="bad_match")
                return 2
            bot.mode = mode2 or bot.mode
            if not bot.bp(mode2, opp):
                log("第 %d 局 BP 失败" % (rnd + 1))
                _tel("error", "session", "round_fail", round=rnd + 1,
                     reason="bp_failed")
                if not getattr(bot, "_bp_no_cancel", False):
                    bot.safe_abort(queued=True, reason="bp_failed")
                return 3
            queued = False
            in_battle = True
            ok = bot.battle(opp, maxb)
            in_battle = not ok
            last_ok = ok
            _tel("event", "session", "round_end", round=rnd + 1,
                 result="battle_done" if ok else "timeout", battle_ok=ok)
            log("第 %d 局结果: %s" % (rnd + 1, "完成战斗" if ok else "超时"))
            _my_sp_list, _opp_sp_list = [], []
            try:
                _byct = getattr(bot, "_pet_by_ct", {}) or {}
                for _ct in (getattr(bot, "battle_team", None) or []):
                    _sp = int(((_byct.get(_ct) or {}).get("id")) or 0)
                    if _sp:
                        _my_sp_list.append(_sp)
                for _sp in (getattr(bot, "opp_species", {}) or {}).values():
                    if _sp:
                        _opp_sp_list.append(int(_sp))
            except Exception:                  # noqa: BLE001
                _my_sp_list, _opp_sp_list = [], []
            try:
                _rec = {
                    "session_id": os.environ.get("FLASH_GUI_SESSION"),
                    "round_index": rnd + 1,
                    "end_reason": "settlement" if ok else bot.end_reason,
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "uid": bot.uid, "mode": bot.mode, "field": bot.field,
                    "enter_s": bot.stat_enter, "match_s": bot.stat_match,
                    "rounds": bot.stat_rounds, "won": bot.stat_won,
                    "battle_s": bot.stat_battle_sec,
                    "my_species": _my_sp_list,
                    "opp_species": _opp_sp_list,
                }
                _sf = os.path.join(CP.WORK, "match_stats.jsonl")
                with open(_sf, "a", encoding="utf-8") as _fh:
                    _fh.write(json.dumps(_rec, ensure_ascii=False) + "\n")
                log("[统计] 本局记录 进巅峰=%ss 匹配=%ss 回合=%s 结果=%s"
                    % (bot.stat_enter, bot.stat_match, bot.stat_rounds,
                       "胜" if bot.stat_won else ("负" if bot.stat_won is not None else "?")))
            except Exception:
                pass
            if not ok:
                if getattr(bot, "need_surrender", False):
                    bot.safe_abort(in_battle=True, reason="battle_timeout")
                break
            if gui_stop_requested():
                break
            _pace = random.uniform(
                float(os.environ.get("HUMAN_PACE_MIN", "5")),
                float(os.environ.get("HUMAN_PACE_MAX", "20")))
            log("[节奏] 下一局前等待 %.1f 秒（模拟人类）" % _pace)
            time.sleep(_pace)
    except KeyboardInterrupt:
        log("用户中断")
        _tel("error", "session", "interrupt")
        bot.safe_abort(in_battle=in_battle, queued=queued, reason="interrupt")
        return 6
    except AccountBusyError as e:
        log("账号状态异常：%r（疑似正在其它客户端在线/顶号），本次不重登" % (str(e)[:80],))
        _tel("error", "session", "account_busy", error=str(e)[:120])
        return 6
    except Exception as e:
        log("异常: %r" % (str(e)[:120],))
        _tel("error", "session", "fatal", error=str(e)[:200])
        bot.safe_abort(in_battle=in_battle, queued=queued, reason="exception")
        return 7
    finally:
        if bot.sess is not None:
            try:
                bot.sess.sock.shutdown(2)
            except OSError:
                pass
            try:
                bot.sess.sock.close()
            except OSError:
                pass
        _tel_close()                             # summary + close（异常已内部吞掉）
    return 0 if last_ok else 4


def main():
    """外层守护：持续连打模式下无限循环，收到停止请求后退出。"""
    _rounds_env = int(os.environ.get("FLASH_ROUNDS", "2") or 2)
    if _rounds_env <= 0:
        while True:
            if gui_stop_requested():
                log("收到停止请求，退出连打")
                return 0
            rc = _run_once()
            if gui_stop_requested():
                log("收到停止请求，退出连打")
                return 0
            wait = random.uniform(20, 40) if rc != 5 else 180.0
            log("[持续连打] 本轮结束 exit=%d，%.0f 秒后重新开始（点“请求停止”退出）"
                % (rc, wait))
            time.sleep(wait)
    tries = int(os.environ.get("RESTART_TRIES", "3"))
    dmin = float(os.environ.get("RESTART_DELAY_MIN", "30"))
    dmax = float(os.environ.get("RESTART_DELAY_MAX", "60"))
    rc = 1
    for attempt in range(1, tries + 1):
        rc = _run_once()
        if rc in (0, 5, 6):
            return rc
        if attempt >= tries:
            break
        wait = random.uniform(dmin, dmax)
        log("[异常重启] exit=%d，%.0f 秒后重试（%d/%d）"
            % (rc, wait, attempt + 1, tries))
        time.sleep(wait)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
