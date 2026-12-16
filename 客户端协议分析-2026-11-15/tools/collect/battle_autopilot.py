"""战斗自动驾驶：把 BattleFSM 的决策真正写进上行包。

分工（这是整套 L2 的正确形态）：
  * **决策**由 `battle_fsm.BattleFSM` + 注入的 policy 做（它只回答"这回合该发什么"）
  * **落地**由本脚本做：拦截客户端自己发的 `2405`(4 字节技能ID)，把技能ID替换成决策值，
    用接管层重算校验字（后续每帧都同步，否则会掉线）

不做"往 TCP 流里插包"——那在 TCP 上做不到（会让序号错位）。只做同长度改写。

模式：
  --dry-run  只打印"本该改成什么"，不改字节（默认）
  --live     真正改写

安全：
  * 只截游戏服端口（自动探测、随重连跟随）
  * 改写后对该连接进入"接管模式"，后续每帧同步校验字
  * 任何异常 → 停止改写、原样放行
  * 跨包帧无法替换校验字时明确报警

用法（管理员，在游戏内）：
    python battle_autopilot.py --dry-run --seconds 1800 --log C:\\pktcap\\battle_auto.log
    python battle_autopilot.py --live    --seconds 1800 --log C:\\pktcap\\battle_auto.log
"""

from __future__ import annotations

# 必须在任何窗口/度量调用之前设置：否则 GetWindowRect 返回缩放后的尺寸，
# 点击坐标会按错误比例换算（实测 3862x2182 被算成 2575x1455）。
try:
    import ctypes as _ct
    _ct.windll.user32.SetProcessDpiAwarenessContext(_ct.c_void_p(-4))   # PER_MONITOR_AWARE_V2
except Exception:                                        # noqa: BLE001
    try:
        _ct.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:                                    # noqa: BLE001
        pass

import argparse
import json
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
sys.path.insert(0, _TOOLS)

try:
    import pydivert
except ImportError:                                   # pragma: no cover
    print("缺少 pydivert")
    sys.exit(2)

from relay_checksum import detect_game_ports, next_checksum, split_frames   # noqa: E402
from seerproto import battle_fsm                                            # noqa: E402
import bp_autopilot as bpa                                                   # noqa: E402

LINES = []
LOG = ""


def out(msg):
    print(msg, flush=True)
    LINES.append(msg)
    flush()


def flush():
    if LOG:
        try:
            with open(LOG, "a", encoding="utf-8") as fh:
                fh.write("\n".join(LINES) + "\n")
            LINES.clear()
        except OSError:
            pass


class Relay:
    """一条连接的校验字接管状态。"""

    def __init__(self):
        self.state = {}
        self.carry = {}
        self.carry_s2c = {}
        self.diverged = set()
        self.seq_seen = {}
        self.rewrites = 0
        self.fixed = 0
        self.unfixable = 0
        self.compared = 0      # 决策 vs 实际 比较次数
        self.agree = 0         # 一致次数（实机一致率）
        self.disagree = 0      # 不一致次数
        self.missed = 0        # 收到 2405 但没有决策
        self.type_skipped = 0
        self.used_this_round = False
        self.recent = []          # 最近事件（掉线时导出）   # 本回合是否已经改写过一个动作  # 表要求的动作类型与客户端包类型不一致，跳过改写
        self.note_pos = 0      # 已经打印过的状态机日志位置


_DATASET = os.path.join(_TOOLS, os.pardir, "capture", "battle_dataset.jsonl")


_DUMP = {"path": ""}
ALLOW_SWITCH = False
BP_ONLY = False          # True=只对 BP 做真改写，战斗动作只记录
AUTO_ACT = False         # True=自动出手（把心跳包改写成技能包）
HIJACK_CMDS = (41228, 2441)   # 可改写成 2405 的命令（实测同为 21 字节）
#   41228=SYSTEM_TIME_CHECK（一局 32~41 次，主载体）；2441=LOAD_PERCENT（备用）
#   注意：1002 心跳实测不是 21 字节，不能做载体
ACTED = {"round": -1}
SHOT_BP = {"done": 0}
SHOT_TURN = {"done": 0}
AUTO_CLICK = False        # True=自动点技能按钮
IDLE_GRACE = 0.35         # 用户空闲至少多少秒才点击（避免打断操作）
SLOT_POS = [(0.2454, 0.8766), (0.4038, 0.8766),
            (0.5622, 0.8766), (0.7225, 0.8766),
            (0.0697, 0.8766)]   # 技能1~4 + 第五技能（按 1622x956 窗口实测标定）   # 技能1~4 + 第五技能
SLOT_SKILL = {}          # 槽位序号 -> 实测学到的技能ID
LAST_CLICK = {"slot": -1}
CLICKED = {"round": -1}
BP_CLICK = {"done": False}
MATCH_LAST = {"t": 0.0}
MODAL_SWEPT = {"round": -1}
WATCHDOG = {"last_s2c": 0.0, "reconnects": 0}
READY_CLICK = {"round": -1}
BP_SESS = None          # BP 阶段的会话（对手阵容/我方背包/被禁）
BP_ACTIONS = {1, 2, 3}  # 要接管的 BP 提交动作


def rewrite_allowed(state, relay, cmd):
    """是否允许改写这个动作包（四道闸门，任何一条不满足就放行原包）。

    1. 只允许 2405；2407 需显式开 ALLOW_SWITCH（实测改换人会掉线）
    2. 本回合已经改过一次 -> 不改（避免同回合多包互相矛盾）
    3. 本回合出现过换人/道具 -> 不改（服务器对这类回合约束更强）
    4. 本回合必须已收到 2595（服务端确认过场上精灵）-> 否则 my_active 可能过期，
       会发出"不属于当前精灵"的技能，服务端判非法并断开
    """
    if cmd == 2407 and not ALLOW_SWITCH:
        return False
    if cmd not in (2405, 2407):
        return False
    if relay.used_this_round:
        return False
    if getattr(state, "irregular_round", -1) == state.round:
        return False
    if getattr(state, "active_confirmed_round", -1) != state.round:
        return False
    return True


SHOT_DIR = r"C:\pktcap\shots"


def bp_auto_sequence():
    """BP 三阶段自动点击（禁选3+确认 -> 首发+确认 -> 出战5+确认）。

    BP 有 29 秒倒计时，期间必须连点，所以临时取消"用户空闲等待"；
    其余场景点击都会点完还原光标、且只在你没操作电脑时进行。
    """
    try:
        import time as _t
        import ui_layout as _ul
        data = _ul.layout()
        if not (data.get("ban_slots") and data.get("ban_confirm")
                and data.get("pick_slots") and data.get("pick_confirm")):
            out("BP 自动：布局缺坐标（ban_slots/ban_confirm/pick_slots/pick_confirm）")
            shot_game("bp_need_calibration")
            return False

        ban_idx, first_idx, pick_idx = [0, 1, 2], 0, [0, 1, 2, 3, 4]
        try:
            if BP_SESS is not None and BP_SESS.opp and BP_SESS.mine:
                opp_order = [p.get("catchTime") for p in BP_SESS.opp]
                mine_order = [p.get("catchTime") for p in BP_SESS.mine]
                _b, _ = bpa.decide(BP_SESS, 1)
                if _b:
                    idx = [opp_order.index(x) for x in _b if x and x in opp_order]
                    if len(idx) >= 3:
                        ban_idx = idx[:3]
                _f, _ = bpa.decide(BP_SESS, 2)
                if _f and _f[0] and _f[0] in mine_order:
                    first_idx = mine_order.index(_f[0])
                _p, _ = bpa.decide(BP_SESS, 3)
                if _p:
                    idx = [mine_order.index(x) for x in _p if x and x in mine_order]
                    if len(idx) >= 5:
                        pick_idx = idx[:5]
        except Exception as e:                           # noqa: BLE001
            out("BP 决策异常（用默认选位）: %s" % e)

        saved_idle = _ul.IDLE_MIN
        _ul.IDLE_MIN = 0.0
        try:
            for i in ban_idx[:3]:
                _ul.click_element("ban_slots", i)
                _t.sleep(0.15)
            _t.sleep(0.5)
            _ul.click_element("ban_confirm")
            out("BP 自动：已禁 %s 并确认" % ban_idx)
            _t.sleep(1.3)

            _ul.click_element("pick_slots", first_idx)
            _t.sleep(0.5)
            _ul.click_element("pick_confirm")
            out("BP 自动：首发 格%d 并确认" % first_idx)
            _t.sleep(1.3)

            for i in pick_idx:
                _ul.click_element("pick_slots", i)
                _t.sleep(0.15)
            _t.sleep(0.5)
            _ul.click_element("pick_confirm")
            out("BP 自动：出战 %s 并确认" % pick_idx)
        finally:
            _ul.IDLE_MIN = saved_idle
        return True
    except Exception as e:                               # noqa: BLE001
        out("BP 自动序列异常: %s" % e)
        return False


def bp_auto_click():
    """BP 禁选阶段自动点击：按决策点 3 个禁选格，再点确认。

    格子顺序 = 对手阵容(41635)的显示顺序，所以 catchTime -> 序号即格子下标。
    坐标在 capture/ui_layout.json 的 ban_slots / ban_confirm。
    """
    try:
        import ui_layout
        if not ui_layout.has("ban_slots", "ban_confirm"):
            out("BP 自动点击：布局缺少 ban_slots/ban_confirm 坐标（已截图待标定）")
            shot_game("bp_need_calibration")
            return False
        picks = []
        try:
            if BP_SESS is not None and BP_SESS.opp:
                _p, _why = bpa.decide(BP_SESS, 1)
                if _p:
                    picks = [x for x in _p if x]
        except Exception:                                # noqa: BLE001
            picks = []
        idxs = []
        if picks and BP_SESS is not None:
            order = [p.get("catchTime") for p in (BP_SESS.opp or [])]
            for ct in picks:
                if ct in order:
                    idxs.append(order.index(ct))
        if len(idxs) < 3:
            idxs = [0, 1, 2]                            # 兜底：前三个
        n_slots = len(ui_layout.layout().get("ban_slots") or [])
        for i in idxs[:3]:
            if i < n_slots or n_slots == 0:
                ok, msg = ui_layout.click_element("ban_slots", i)
                out("BP 点禁选 格%d: %s" % (i, msg))
        ok, msg = ui_layout.click_element("ban_confirm")
        out("BP 点确认: %s" % msg)
        return ok
    except Exception as e:                               # noqa: BLE001
        out("BP 自动点击异常: %s" % e)
        return False


def click_slot(idx):
    """点第 idx 个技能槽（0~3=技能1~4，4=第五技能）。"""
    try:
        import sys as _s
        _s.path.insert(0, os.path.join(_TOOLS, "collect"))
        from ui_click import click_frac_restore
        fx, fy = SLOT_POS[idx]
        try:
            import ui_layout
            pt = ui_layout.get_point("skill_slots", idx)
            if pt:
                fx, fy = pt
        except Exception:                                # noqa: BLE001
            pass
        # 还原式点击：点完立刻把鼠标还回去；只在你连续操作时让路
        ok, msg = click_frac_restore(fx, fy, idle_min=IDLE_GRACE)
        if ok:
            LAST_CLICK["slot"] = idx
            out("自动点击: 技能槽%d (%.3f,%.3f) %s" % (idx + 1, fx, fy, msg))
        else:
            out("自动点击失败（未抢鼠标）: %s" % msg)
        return ok
    except Exception as e:                               # noqa: BLE001
        out("自动点击异常: %s" % e)
        return False


def shot_game(tag):
    """截图游戏窗口（失败不影响主流程）。"""
    try:
        import ctypes
        import ctypes.wintypes as wt
        from PIL import ImageGrab
        user32 = ctypes.windll.user32
        hwnd = [0]

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def _enum(h, _p):
            if user32.IsWindowVisible(h):
                n = user32.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(h, b, n + 1)
                    if "赛尔号" in b.value:
                        hwnd[0] = h
                        return False
            return True

        user32.EnumWindows(_enum, 0)
        if not hwnd[0]:
            return False
        r = wt.RECT()
        user32.GetWindowRect(hwnd[0], ctypes.byref(r))
        os.makedirs(SHOT_DIR, exist_ok=True)
        path = os.path.join(SHOT_DIR, "%s.png" % tag)
        ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(path)
        out("截图: %s" % path)
        return True
    except Exception as e:                               # noqa: BLE001
        out("截图失败: %s" % e)
        return False


def note_event(relay, text):
    """把重要事件塞进环形缓冲，掉线时一次性导出。"""
    try:
        relay.recent.append(text)
        if len(relay.recent) > 25:
            del relay.recent[0]
    except Exception:                                    # noqa: BLE001
        pass


def dump_frame(direction, cmd, body):
    """把所有帧追加到转储文件，供事后离线分析（找"哪个命令带对手信息"）。"""
    if not _DUMP["path"]:
        return
    try:
        with open(_DUMP["path"], "a", encoding="utf-8") as fh:
            fh.write("%s\t%d\t%d\t%s\n" % (direction, cmd, len(body), body.hex()))
    except OSError:
        pass


def log_battle_sample(fsm, actual_skill, decided_skill):
    """把「当时的战斗状态 + 实际出的招」写成一条训练样本。

    为什么要记：现有的 1231 场战报几乎都是 6v6，且没有护盾/能力等级/buff 这些
    `2595` 特征。3v3 的实战数据只能从这里开始积累，才能让策略真正贴合。

    特征全部来自已解出的协议：场上 catchTime、护盾、六项能力等级、buff 数、我方 HP。
    """
    st = fsm.state
    try:
        my_active = st.my_active_pet()
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "myUID": st.my_uid,
            "round": st.round,
            "myPetId": my_active.get("id", 0),
            "myCatchTime": st.my_active,
            "mySkills": [s.get("skillId", 0) for s in my_active.get("skillSlots", [])],
            "oppActiveCatchTime": st.opp_active,
            "myHP": st.hp.get(st.my_active),
            "shield": st.shield,
            "abilityLv": st.ability_lv,
            "myBuffIds": [b.get("id") for b in (st.my_buffs or [])],
            "oppBuffIds": [b.get("id") for b in (st.opp_buffs or [])],
            "decidedSkill": decided_skill,
            "actualSkill": actual_skill,
        }
        os.makedirs(os.path.dirname(os.path.abspath(_DATASET)), exist_ok=True)
        with open(_DATASET, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:                                     # noqa: BLE001
        pass


def pump_notes(fsm, relay):
    """把状态机新产生的日志实时打印出来（否则只能等退出才看到）。"""
    log = fsm.log
    while relay.note_pos < len(log):
        phase, rnd, msg = log[relay.note_pos]
        relay.note_pos += 1
        out("[%s r%s] %s" % (phase, rnd, msg))


def run_with_handle(ports, fsm, relay, deadline, live):
    flt = " or ".join("tcp.SrcPort == %d or tcp.DstPort == %d" % (p, p) for p in ports)
    out("打开句柄，端口 %s（%s）" % (sorted(ports), "LIVE 改写" if live else "dry-run"))
    try:
        w = pydivert.WinDivert(flt, recalculate_checksums=True)
        w.open()
    except OSError as e:
        out("WinDivert 打开失败: %s（需要管理员）" % e)
        return "error"

    reason = {"v": None}

    def controller():
        cur = set(ports)
        while reason["v"] is None:
            time.sleep(2)
            if time.time() > deadline:
                reason["v"] = "timeout"
                break
            new = set(detect_game_ports())
            if new and new != cur:
                reason["v"] = "ports"
                out("端口变化 %s -> %s，重开句柄" % (sorted(cur), sorted(new)))
                break
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass

    threading.Thread(target=controller, daemon=True).start()

    try:
        while reason["v"] is None:
            pkt = w.recv()
            if pkt is None:
                break
            payload = bytes(pkt.payload or b"")
            is_c2s = pkt.dst_port in ports
            # FIN/RST 通常在空载荷包里，必须在"空载荷跳过"之前判断，否则永远看不到断开
            if pkt.tcp and (pkt.tcp.fin or pkt.tcp.rst) and not is_c2s:
                out("!! 服务端 %s [round=%s phase=%s 已改写=%d 已同步=%d 类型跳过=%d]"
                    % ("FIN" if pkt.tcp.fin else "RST",
                       fsm.state.round, fsm.state.phase, relay.rewrites,
                       relay.fixed, relay.type_skipped))
                out("   最近事件（最多 25 条）:")
                for _e in relay.recent[-25:]:
                    out("     " + _e)
                flush()
            if pkt.tcp and (pkt.tcp.fin or pkt.tcp.rst) and is_c2s:
                out("!! 客户端 %s [round=%s 已改写=%d]"
                    % ("FIN" if pkt.tcp.fin else "RST",
                       fsm.state.round, relay.rewrites))
                flush()
            if not payload:
                w.send(pkt)
                continue
            key = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)

            # ---- S2C：只喂状态机（顺便做跨包重组） ----
            if not is_c2s:

                skey = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)
                sbuf = relay.carry_s2c.get(skey, b"") + payload
                frames, stail = split_frames(sbuf)
                relay.carry_s2c[skey] = stail if len(stail) <= 262144 else b""
                import time as _tw
                WATCHDOG["last_s2c"] = _tw.time()
                for (off, total, _ver, cmd, _chk) in frames:
                    dump_frame("S", cmd, sbuf[off + 17:off + total])
                    # 服务端结果码：S2C 帧头 @13；>1000 = 业务错误
                    if total >= 21:
                        _res = int.from_bytes(sbuf[off + 13:off + 17], "big")
                        if _res > 1000:
                            out("!! 服务端错误 res=%d [cmd=%d r=%s]"
                                % (_res, cmd, fsm.state.round))
                            note_event(relay, "ERR res=%d cmd=%d r=%s"
                                       % (_res, cmd, fsm.state.round))
                            flush()
                    # ---- 自动点击技能按钮（客户端自己发包，状态一致）----
                    if AUTO_CLICK and cmd == 47341 and CLICKED["round"] != fsm.state.round:
                        CLICKED["round"] = fsm.state.round
                        _pa = fsm.pending_action
                        _want = None
                        if _pa is not None and _pa.cmd == 2405:
                            _want = int.from_bytes(_pa.body, "big")
                        _slot = 0
                        if _want:
                            for _i, _sk in SLOT_SKILL.items():
                                if _sk == _want:
                                    _slot = _i
                                    break
                        # 点一次可能不生效（焦点/延迟），起一个短线程重试：
                        # 若 1.2 秒内客户端没发出 2405，就换下一个槽位再点，最多 4 次
                        _want_slot = _slot

                        def _click_retry(round_no, want_slot):
                            import time as _t
                            for attempt in range(4):
                                if attempt >= 2:
                                    # 连续两次没反应，多半是弹窗挡住了 -> 先点确认
                                    try:
                                        import ui_layout as _ul3
                                        if _ul3.has("modal_confirm"):
                                            _ok, _m = _ul3.click_element("modal_confirm")
                                            out("尝试点掉弹窗: %s" % _m)
                                            _t.sleep(0.6)
                                    except Exception:      # noqa: BLE001
                                        pass
                                click_slot((want_slot + attempt) % 4)
                                _t.sleep(1.2)
                                st = fsm.state
                                if st.round != round_no or st.last_skill:
                                    return
                            out("自动点击：本回合 4 次点击均无响应（r%s）" % round_no)

                        import threading as _thk
                        _thk.Thread(target=_click_retry,
                                    args=(fsm.state.round, _want_slot),
                                    daemon=True).start()

                    # ---- 出招请求截图（标定技能按钮坐标）----
                    if cmd == 47341 and SHOT_TURN["done"] < 6:
                        SHOT_TURN["done"] += 1
                        shot_game("turn_%02d_r%s" % (SHOT_TURN["done"], fsm.state.round))

                    if cmd == 2506:
                        BP_CLICK["done"] = False      # 新一局可以再触发 BP 自动
                    # ---- 战斗开始前清掉残留的 BP 超时弹窗 ----
                    if AUTO_CLICK and cmd in (2503, 2504) \
                            and MODAL_SWEPT["round"] != fsm.state.round:
                        MODAL_SWEPT["round"] = fsm.state.round
                        try:
                            import ui_layout as _ul4
                            if _ul4.has("modal_confirm"):
                                for _k in range(3):
                                    _ok, _m = _ul4.click_element("modal_confirm")
                                    out("清理弹窗 %d: %s" % (_k + 1, _m))
                                    import time as _t5
                                    _t5.sleep(0.4)
                        except Exception:          # noqa: BLE001
                            pass

                    # ---- BP 自动序列：禁选/首发/出战 一键点完 ----
                    if False:   # S2C 不足以判断 BP 界面，改由 C2S 45139 触发
                        BP_CLICK["done"] = True

                        def _bp_thread():
                            import time as _t
                            _t.sleep(0.8)          # 等 41635/43706 到达
                            shot_game("bp_start")
                            bp_auto_sequence()
                        import threading as _th
                        _th.Thread(target=_bp_thread, daemon=True).start()

                    # ---- 准备按钮（布局里有才点）----
                    if AUTO_CLICK and cmd == 2503 and READY_CLICK["round"] != fsm.state.round:
                        READY_CLICK["round"] = fsm.state.round
                        try:
                            import ui_layout as _ul2
                            if _ul2.has("ready_button"):
                                _ok, _msg = _ul2.click_element("ready_button")
                                out("点准备: %s" % _msg)
                        except Exception:          # noqa: BLE001
                            pass

                    # ---- BP 阶段截图（用于标定禁选界面坐标）----
                    if cmd in (45139, 45137, 45140, 45141, 45142, 45143) \
                            and SHOT_BP["done"] < 8:
                        SHOT_BP["done"] += 1
                        shot_game("bp_%02d_cmd%d" % (SHOT_BP["done"], cmd))

                    # ---- BP 阶段数据：对手阵容 / 我方背包 / 被禁 ----
                    if BP_SESS is not None and cmd in (41635, 43706, 45143, 45144):
                        try:
                            _b = sbuf[off + 17:off + total]
                            if cmd == 41635:
                                _d = bpa.bags.decode_other_pet_response(_b)
                                if _d.get("pets"):
                                    BP_SESS.opp = _d["pets"]
                                    out("BP: 收到对手阵容 %d 只" % len(_d["pets"]))
                            elif cmd == 43706:
                                _d = bpa.bags.decode_backpack_response(_b)
                                _mine = []
                                for _g in _d.get("groups", []):
                                    _mine += _g.get("pets", [])
                                if _mine:
                                    BP_SESS.mine = _mine
                                    out("BP: 收到我方背包 %d 只" % len(_mine))
                            elif cmd == 45143 and len(_b) == 16:
                                BP_SESS.rival_banned = [
                                    int.from_bytes(_b[4 + i * 4:8 + i * 4], "big")
                                    for i in range(3)]
                                out("BP: 对手禁掉我方 %s" % BP_SESS.rival_banned)
                        except Exception as _e:        # noqa: BLE001
                            out("BP 解析 cmd=%d 失败: %s" % (cmd, _e))
                    if cmd in (2595, 2505):
                        relay.used_this_round = False   # 重置本回合改写标志
                    try:
                        for _act in fsm.on_frame("S", cmd, sbuf[off + 17:off + total]):
                            pass
                    except Exception as e:            # noqa: BLE001
                        out("状态机处理 S2C %d 异常: %s" % (cmd, e))
                    pump_notes(fsm, relay)
                w.send(pkt)
                continue

            # ---- C2S：重传去重 + 状态机 + 改写 ----
            seen = relay.seq_seen.setdefault(key, set())
            if pkt.tcp and pkt.tcp.seq_num in seen:
                w.send(pkt)
                continue
            if pkt.tcp:
                seen.add(pkt.tcp.seq_num)
                if len(seen) > 800:
                    seen.clear()

            carry = relay.carry.get(key, b"")
            buf = carry + payload
            frames, tail = split_frames(buf)
            relay.carry[key] = tail if len(tail) <= 65536 else b""
            if not frames:
                w.send(pkt)
                continue

            newbuf = bytearray(payload)
            base = len(carry)
            changed = False
            # 自动识别 uid：C2S 帧头第 13..17 字节是我方 userID
            if not fsm.state.my_uid and len(buf) >= 13:
                _uid = int.from_bytes(buf[9:13], "big")
                if 100000 <= _uid < 2 ** 31:
                    fsm.state.my_uid = _uid
                    out("自动识别我方 userID = %d" % _uid)
            for (off, total, _ver, cmd, chk) in frames:
                if cmd <= 1000:
                    continue
                body = buf[off + 17:off + total]
                state = relay.state.get(key)
                if state is None:
                    relay.state[key] = chk
                    continue
                start = off - base
                in_pkt = 0 <= start and start + total <= len(newbuf)
                expect = next_checksum(state, cmd, body)

                # ---- BP 改写：45144 三次提交（禁选/首发/出战），正文 32 字节 ----
                if cmd == 45144 and len(body) == 32 and in_pkt and BP_SESS is not None:
                    _v = [int.from_bytes(body[i * 4:i * 4 + 4], "big") for i in range(8)]
                    _act, _mt, _rival, _slots = _v[0], _v[1], _v[2], _v[3:8]
                    if _act == 2 and _slots and _slots[0]:
                        BP_SESS.first_ct = _slots[0]      # 首发，action=3 要排除
                    if _act in BP_ACTIONS and AUTO_CLICK:
                        # UI 点击已经在提交 BP，relay 再改会造成"双重操作"-> 服务端 FIN
                        out("BP action=%d：已由 UI 点击提交，relay 不改写" % _act)
                    elif _act in BP_ACTIONS:
                        if _act == 3 and not (BP_SESS.rival_banned or []):
                            out("BP action=3 跳过改写：还不知道对手禁了我哪 3 只"
                                "（否则可能把被禁精灵排出战）")
                            _pick, _why = None, "缺少 45143"
                        else:
                            _pick, _why = bpa.decide(BP_SESS, _act)
                        if _pick is None:
                            if _why != "缺少 45143":
                                out("BP action=%d 跳过: %s" % (_act, _why))
                        else:
                            _same = (_pick == _slots)
                            if live and not _same:
                                _nb = (_act.to_bytes(4, "big") + _mt.to_bytes(4, "big")
                                       + _rival.to_bytes(4, "big")
                                       + b"".join(int(x).to_bytes(4, "big") for x in _pick))
                                newbuf[start + 17:start + total] = _nb
                                _expect = next_checksum(state, cmd, _nb)
                                newbuf[start + 13:start + 17] = _expect.to_bytes(4, "big")
                                changed = True
                                relay.diverged.add(key)
                                relay.rewrites += 1
                                relay.state[key] = _expect
                                if _act == 2 and _pick:
                                    BP_SESS.first_ct = _pick[0]
                                note_event(relay, "BP act=%d %s=>%s"
                                           % (_act, _slots, _pick))
                                out("BP 改写 action=%d: 原=%s 决策=%s（%s）"
                                    % (_act, _slots, _pick, _why))
                                continue
                            else:
                                out("BP action=%d: 原=%s 决策=%s（%s）%s"
                                    % (_act, _slots, _pick, _why,
                                       "（本来就一致）" if _same else "→ [dry-run 未改]"))

                # ---- 动作改写：只做**同类型**改写 ----
                # 2405(出招) 只改技能ID；2407(换人) 只改目标 catchTime。
                # 实测跨类型改写（把 2405 改成 2407）会被服务端判违规并断开，
                # 所以类型不一致时直接放行客户端原包，只记日志。
                _allow = rewrite_allowed(fsm.state, relay, cmd)
                if _allow and len(body) == 4 and in_pkt:
                    _pend = fsm.pending_action
                    if _pend is not None and _pend.cmd in (2405, 2407) and len(_pend.body) == 4:
                        _tgt_cmd = _pend.cmd
                        _tgt_body = _pend.body
                        _decided = int.from_bytes(_tgt_body, "big")
                        _actual = int.from_bytes(body, "big")
                        # 类型必须一致：2405(出招) 只能改技能、2407(换人) 只能改目标。
                        # 实测把 2405 改成 2407 会被服务端判违规并断开（回合中途自发换人）。
                        if cmd != _tgt_cmd:
                            relay.type_skipped += 1
                            # 放弃这一手（换人不执行），推进游标避免无限重复请求
                            _skip_txt = "表要求 %d，客户端发的是 %d" % (_tgt_cmd, cmd)
                            try:
                                if hasattr(fsm.policy, "commit"):
                                    fsm.policy.commit(fsm.state)
                                fsm.state.must_switch = False
                                fsm.state.pending_switch_from = 0
                                fsm._refresh_decision("放弃换人")
                            except Exception:             # noqa: BLE001
                                pass
                            if live:
                                out("跳过：%s（类型不一致，放弃这一手并推进游标）" % _skip_txt)
                        elif body != _tgt_body:
                            if live and not BP_ONLY:
                                newbuf[start + 5:start + 9] = _tgt_cmd.to_bytes(4, "big")
                                newbuf[start + 17:start + total] = _tgt_body
                                expect = next_checksum(state, _tgt_cmd, _tgt_body)
                                newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                                changed = True
                                relay.diverged.add(key)
                                relay.rewrites += 1
                                relay.used_this_round = True
                                note_event(relay, "RW %d->%d %d=>%d r=%s"
                                           % (cmd, _tgt_cmd, _actual, _decided,
                                              fsm.state.round))
                                out("改写 %d -> %d: 原 %d => 决策 %d "
                                    "[r%s 新校验字=%s]"
                                    % (cmd, _tgt_cmd, _actual, _decided,
                                       fsm.state.round, expect))
                                try:
                                    fsm.on_frame("C", _tgt_cmd, _tgt_body)
                                except Exception:         # noqa: BLE001
                                    pass
                                relay.state[key] = expect
                                continue
                            else:
                                relay.disagree += 1
                                _opp = (fsm.state.opp_pets.get(fsm.state.opp_active) or {})
                                out("%d 决策=%d(%s) 实际=%d(%s) **不一致**（dry-run 未改）"
                                    " [我的=%s 对手=%s r=%s]"
                                    % (cmd, _decided,
                                       "换人" if _tgt_cmd == 2407 else "技能",
                                       _actual, "换人" if cmd == 2407 else "技能",
                                       fsm.state.my_active_pet().get("id", 0),
                                       _opp.get("id", 0), fsm.state.round))
                        else:
                            relay.agree += 1
                            out("%d 决策=%d 实际=%d 一致" % (cmd, _decided, _actual))
                        relay.compared += 1
                        log_battle_sample(fsm, _actual, _decided)
                    elif _pend is None:
                        relay.missed += 1
                        out("%d 到达但没有决策（错过出招请求？）实际 %d"
                            % (cmd, int.from_bytes(body, "big")))

                # ---- 学习 按钮->技能 映射（客户端发包后立刻记录）----
                if AUTO_CLICK and cmd == 2405 and len(body) == 4 \
                        and LAST_CLICK["slot"] >= 0:
                    _learned = int.from_bytes(body, "big")
                    if _learned:
                        SLOT_SKILL[LAST_CLICK["slot"]] = _learned
                        out("学到映射: 槽位%d -> 技能 %d" % (LAST_CLICK["slot"] + 1, _learned))
                        LAST_CLICK["slot"] = -1

                # ---- 客户端进入 BP（C2S 45139）-> 启动 BP 自动序列 ----
                if AUTO_CLICK and cmd == 45139 and not BP_CLICK["done"]:
                    BP_CLICK["done"] = True
                    out("检测到进入 BP（C2S 45139），启动自动禁选/首发/出战")

                    def _bp_thread2():
                        import time as _t
                        _t.sleep(1.0)
                        shot_game("bp_start2")
                        bp_auto_sequence()
                    import threading as _th2
                    _th2.Thread(target=_bp_thread2, daemon=True).start()

                # ---- 自动出手：把心跳改写成技能（21 字节同长）----
                if (AUTO_ACT and cmd in HIJACK_CMDS and len(body) == 4
                        and in_pkt and ACTED["round"] != fsm.state.round):
                    _pa = fsm.pending_action
                    if (_pa is not None and _pa.cmd == 2405
                            and rewrite_allowed(fsm.state, relay, 2405)):
                        _sid = int.from_bytes(_pa.body, "big")
                        newbuf[start + 5:start + 9] = (2405).to_bytes(4, "big")
                        newbuf[start + 17:start + total] = _pa.body
                        _expect = next_checksum(state, 2405, _pa.body)
                        newbuf[start + 13:start + 17] = _expect.to_bytes(4, "big")
                        changed = True
                        relay.diverged.add(key)
                        relay.rewrites += 1
                        relay.used_this_round = True
                        ACTED["round"] = fsm.state.round
                        note_event(relay, "AUTO %d=>2405 %d r=%s"
                                   % (cmd, _sid, fsm.state.round))
                        out("自动出手: cmd %d -> 技能 %d [r%s 新校验字=%s]"
                            % (cmd, _sid, fsm.state.round, _expect))
                        try:
                            fsm.on_frame("C", 2405, _pa.body)
                        except Exception:             # noqa: BLE001
                            pass
                        relay.state[key] = _expect
                        pkt.payload = bytes(newbuf)
                        w.send(pkt)
                        continue

                # ---- 分叉后：后续每帧都要同步校验字 ----
                if live and key in relay.diverged and in_pkt and expect != chk:
                    newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                    changed = True
                    relay.fixed += 1
                elif live and key in relay.diverged and not in_pkt:
                    relay.unfixable += 1
                    out("⚠️ 分叉后有一帧跨包、无法替换校验字（cmd=%d）" % cmd)

                # 未改写的包也要喂给状态机：否则 2405 不会被记为"我方出招"，
                # 游标不推进、last_skill 不更新（dry-run 下尤其明显）。
                try:
                    fsm.on_frame("C", cmd, body)
                except Exception as e:                # noqa: BLE001
                    out("状态机处理 C2S %d 异常: %s" % (cmd, e))
                pump_notes(fsm, relay)
                relay.state[key] = expect
            if changed:
                pkt.payload = bytes(newbuf)
            w.send(pkt)
    except BaseException as e:                        # noqa: BLE001
        import traceback as _tb
        out("内层循环结束: %s: %s" % (type(e).__name__, e))
        out(_tb.format_exc())
    finally:
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass
    return reason["v"] or "closed"


def main(argv=None) -> int:
    global LOG, ALLOW_SWITCH, BP_SESS, BP_ONLY, AUTO_ACT, AUTO_CLICK
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=False)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--seconds", type=float, default=1800.0)
    ap.add_argument("--uid", type=int, default=0, help="我方 userID（0=自动从 C2S 帧头取）")
    ap.add_argument("--log", default="")
    ap.add_argument("--dump-frames", default="",
                    help="把一局的所有帧转储到这个文件（离线分析用）")
    ap.add_argument("--shot-every", type=float, default=0,
                    help="每 N 秒截一张游戏窗口图（标定 UI 用，存 C:\\pktcap\\shots）")
    ap.add_argument("--auto-match", action="store_true", default=False,
                    help="自动进入巅峰并开始匹配（需 ui_layout.json 里的 match_flow 坐标）")
    ap.add_argument("--idle-grace", type=float, default=0.35,
                    help="用户空闲至少 N 秒才点击（默认 0.35）")
    ap.add_argument("--allow-input", action="store_true", default=False,
                    help="允许降级到 SendInput 点击（会移动并抢用物理鼠标）")
    ap.add_argument("--auto-click", action="store_true", default=False,
                    help="自动点击技能按钮（客户端自己发包，状态一致）")
    ap.add_argument("--auto-act", action="store_true", default=False,
                    help="自动出手：把心跳包改写成技能包，玩家无需点击")
    ap.add_argument("--bp-only", action="store_true", default=False,
                    help="只对 BP(45144) 做真改写，战斗动作仅记录（隔离验证用）")
    ap.add_argument("--rewrite-switch", action="store_true", default=False,
                    help="允许改写换人(2407)。默认关：实测改换人会掉线")
    ap.add_argument("--policy", choices=("script", "learned", "first"),
                    default="script",
                    help="script=严格按你的出招表执行(默认,等同重聚)；learned=从战报学；first=占位")
    ap.add_argument("--package", default="",
                    help="方案目录（seer_cfg\\Peak\\<方案名>）；空=用覆盖最多的方案")
    args = ap.parse_args(argv)
    LOG = args.log
    _DUMP["path"] = args.dump_frames or ""
    ALLOW_SWITCH = args.rewrite_switch
    BP_ONLY = args.bp_only
    live = args.live and not args.dry_run
    def _watchdog_loop():
        import time as _t
        import ui_layout as _ul
        WATCHDOG["last_s2c"] = _t.time()
        _t.sleep(8)
        while True:
            _t.sleep(6)
            try:
                idle = _t.time() - WATCHDOG["last_s2c"]
                if idle < 14:
                    continue
                if fsm.state.phase in ("fighting", "ready"):
                    continue
                if WATCHDOG["reconnects"] >= 3:
                    out("看门狗：连续重连无效，**会话已失效，需要重新登录游戏**")
                    WATCHDOG["reconnects"] = 0
                    _t.sleep(300)
                    continue
                out("看门狗：%.0fs 无服务端数据，尝试重连/重新匹配" % idle)
                shot_game("watchdog")
                # 两种弹窗的确认按钮位置不同，都点一遍
                for _name in ("reconnect_confirm", "modal_confirm"):
                    if _ul.has(_name):
                        _o, _m = _ul.click_element(_name)
                        out("看门狗: 点 %s -> %s" % (_name, _m))
                        _t.sleep(0.6)
                WATCHDOG["reconnects"] += 1
                _t.sleep(2.5)
                if _ul.has("match_button"):
                    _ul.click_element("match_button")       # 再尝试匹配
                    _t.sleep(1.5)
                WATCHDOG["last_s2c"] = _t.time()
            except Exception as e:                           # noqa: BLE001
                out("看门狗异常: %s" % e)

    import threading as _thw
    _thw.Thread(target=_watchdog_loop, daemon=True).start()

    if args.auto_match:
        def _match_loop():
            import time as _t
            import ui_layout as _ul
            flow = _ul.layout().get("match_flow") or []
            if not flow:
                out("自动匹配：布局缺少 match_flow，已截图待标定")
                shot_game("match_need_calibration")
                return
            while True:
                _t.sleep(6)
                try:
                    # 冷却 15 秒，且 BP 进行中不点匹配（否则会把 BP 界面点掉）
                    if _t.time() - MATCH_LAST["t"] < 15:
                        continue
                    if BP_CLICK["done"] and fsm.state.phase not in ("fighting",):
                        continue
                    if fsm.state.phase in ("fighting", "ready"):
                        continue
                    MATCH_LAST["t"] = _t.time()
                    for name in flow:
                        ok, msg = _ul.click_element(name)
                        out("自动匹配: 点 %s -> %s" % (name, msg))
                        _t.sleep(1.2)
                except Exception as e:                   # noqa: BLE001
                    out("自动匹配异常: %s" % e)
        import threading as _th
        _th.Thread(target=_match_loop, daemon=True).start()
        out("已开启自动匹配（每 6 秒尝试一次）")
    if args.shot_every > 0:
        def _shot_loop():
            import time as _t
            n = 0
            while n < 60:
                _t.sleep(args.shot_every)
                n += 1
                shot_game("ui_%02d" % n)
        import threading as _th
        _th.Thread(target=_shot_loop, daemon=True).start()
        out("已开启周期截图: 每 %.0f 秒一张" % args.shot_every)
    AUTO_ACT = bool(args.auto_act and live)
    AUTO_CLICK = bool(args.auto_click)
    IDLE_GRACE = float(args.idle_grace)
    try:
        import ui_layout as _ul0
        _ul0.ALLOW_FOREGROUND_INPUT = bool(args.allow_input)
    except Exception:                            # noqa: BLE001
        pass
    if args.auto_act and not live:
        out("--auto-act 需要配合 --live；已忽略")
    BP_SESS = bpa.Session()

    policy = battle_fsm.policy_first_skill
    if args.policy == "script":
        try:
            sys.path.insert(0, os.path.join(_TOOLS, "report"))
            from script_policy import ScriptPolicy
            policy = ScriptPolicy(package=args.package) if args.package else ScriptPolicy()
            st = policy.stats()
            out("出招策略: 规则表（方案 %s / %d 只精灵 / %d 条对位规则 / %d 条切换规则）"
                % (st["package"], st["pets_with_plan"], st["vs_rules"], st["switch_rules"]))
            if st["pets_with_plan"] == 0:
                out("警告：该方案没有解析出任何出招表，回退到'选第一个技能'")
                policy = battle_fsm.policy_first_skill
        except Exception as e:                        # noqa: BLE001
            out("加载规则表失败(%s)，回退到'选第一个技能'" % e)
            policy = battle_fsm.policy_first_skill
    elif args.policy == "learned":
        try:
            sys.path.insert(0, os.path.join(_TOOLS, "report"))
            from skill_policy import SkillPolicy
            policy = SkillPolicy()
            out("出招策略: 学自战报（留出集精确 %.1f%% / top3 %.1f%%）"
                % ((policy.meta.get("holdout_accuracy") or 0) * 100,
                   (policy.meta.get("holdout_top3") or 0) * 100))
        except Exception as e:                        # noqa: BLE001
            out("加载学到策略失败(%s)，回退到'选第一个技能'" % e)
            policy = battle_fsm.policy_first_skill

    out("模式: %s" % ("LIVE 改写" if live else "dry-run(只记录)"))
    out("时长: %.0fs（端口随重连自动跟随）" % args.seconds)

    fsm = battle_fsm.BattleFSM(my_uid=args.uid, policy=policy)

    # 预载我方精灵缓存（43706 有服务端缓存，可能整局都不再发）
    _cache = os.path.join(_TOOLS, os.pardir, "capture", "my_pets_cache.json")
    if os.path.exists(_cache):
        try:
            import json as _json
            _pets = _json.load(open(_cache, encoding="utf-8"))
            for _ct, _p in _pets.items():
                fsm.state.my_pets[int(_ct)] = {
                    "id": _p.get("id", 0), "catchTime": int(_ct),
                    "level": _p.get("level", 0),
                    "name": _p.get("name", ""),
                    "skillSlots": [{"skillId": x} for x in _p.get("skills", [])],
                }
            out("预载我方精灵缓存: %d 只（等真实 43706 到了会覆盖）" % len(fsm.state.my_pets))
        except Exception as e:                        # noqa: BLE001
            out("加载精灵缓存失败: %s" % e)
    relay = Relay()
    deadline = time.time() + args.seconds
    idle = False
    while time.time() < deadline:
        ports = detect_game_ports()
        if not ports:
            if not idle:
                out("当前没有游戏服连接，等待客户端进入游戏…")
                idle = True
            time.sleep(3)
            continue
        idle = False
        why = run_with_handle(ports, fsm, relay, deadline, live)
        if why == "error":
            return 3
        if why == "timeout":
            break
        time.sleep(1)

    out("")
    out("统记: 改写 %d 次, 类型不符跳过 %d 次, 同步校验字 %d 帧, 无法同步 %d 帧"
        % (relay.rewrites, relay.type_skipped, relay.fixed, relay.unfixable))
    if relay.compared:
        out("实机一致率: %d / %d = %.1f%%（不一致 %d 次）"
            % (relay.agree, relay.compared,
               relay.agree * 100.0 / relay.compared, relay.disagree))
    if relay.missed:
        out("收到 2405 但没有决策: %d 次（说明 47341 没抓到或时序不同）" % relay.missed)
    st = fsm.state
    out("战斗状态: phase=%s round=%s 场上=%s HP记录=%d 结果=%s"
        % (st.phase, st.round, st.my_active, len(st.hp), st.result))
    out("最近状态日志:")
    for phase, rnd, msg in fsm.log[-10:]:
        out("   [%s r%s] %s" % (phase, rnd, msg))
    if live and relay.rewrites:
        out("注意：已改过包，若中途退出建议重连一次游戏")
    flush()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BaseException:                             # noqa: BLE001
        import traceback as _tb
        out("unhandled exception:")
        out(_tb.format_exc())
        flush()
        raise
