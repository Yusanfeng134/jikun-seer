"""实时助手（只读）：增量解析采集循环产出的 pcapng 分段，滚动打印当前局面。

配套：`tools\\collect\\start_live.ps1` 以管理员启动采集循环，每 3 秒产出一个
`C:\\pkttail\\out\\seg_00001.pcapng` 这样的分段文件；本脚本轮询该目录，
每来一段就解析、累积事件、刷新视图。

用法：
    python live_assistant.py                      # 默认看 C:\\pkttail\\out
    python live_assistant.py --dir C:\\pkttail\\out --interval 1.0
    python live_assistant.py --once               # 只解析已有分段并打印，不循环

按键：Ctrl+C 退出（不会停采集；要停采集另建 C:\\pkttail\\stop.flag 或跑 stop 脚本）。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "collect"))

from seerproto import bags, battle, commands  # noqa: E402

# 复用回放解析器的取帧逻辑
from replay_report import REASON_TEXT, frames_of, read_pcapng  # noqa: E402

try:
    from names import pet_name, skill_name  # noqa: E402
except ImportError:                                   # pragma: no cover
    def pet_name(pid):
        return "精灵#%d" % pid

    def skill_name(sid):
        return "技能#%d" % sid


class State:
    def __init__(self, full=False):
        self.full = full        # True = 保留全部战斗动作（赛后复盘用）
        self.self_uid = None
        self.frames = 0
        self.segments = 0
        self.last_update = 0.0
        # 巅峰
        self.join_type = None
        self.match = None
        self.bp = {}          # action -> (matchType, rival, pets[])
        self.banned_by_rival = None
        self.opponent = []    # [(catchTime, id, level, hp, maxHp, bag)]
        self.pending_ban = None  # 待落盘的 BP 样本（等对手阵容/我方精灵齐）
        self.my_lead = None      # 我方首发 catchTime（45144 action=2）
        self.my_picks = []       # 我方出战 catchTime（45144 action=3）
        self.opp_raw = []      # 41635 的原始 pets（建议引擎需要完整属性）
        self.my_pets = {}     # catchTime -> pet dict
        # 战斗
        self.round = None
        self.last_actions = []   # 最近几条战斗文本
        self.result = None
        # 最近命令
        self.recent = []

    def label(self, cth, other=False):
        if other:
            for c, pid, lv, hp, mx, bag in self.opponent:
                if c == cth:
                    return "%s(Lv%d)" % (pet_name(pid), lv)
            return "?"
        p = self.my_pets.get(cth)
        return pet_name(p["id"]) if p else "?"


_DATASET = os.path.join(_TOOLS, os.pardir, "capture", "bp_dataset.jsonl")


def log_bp_dataset(state, banned_catchtimes, match_type, rival_uid):
    """把「对手 12 只 + 我实际禁了哪 3 只」写成一条训练样本。

    为什么要记：历史 1232 场战报里 `our_banned` 全是 0（文本战报不记录我方禁选），
    所以"学用户的禁选偏好"只能靠从此以后从协议层抓。

    注意：45144 到的时候 41635/43706 可能还没到，所以先挂起到 state.pending_ban，
    等数据齐了由 flush_pending() 落盘。
    """
    state.pending_ban = {"catchTimes": [x for x in banned_catchtimes if x],
                         "matchType": match_type, "rival": rival_uid}
    flush_pending(state)


def flush_pending(state):
    """数据齐了就写一条样本。"""
    p = getattr(state, "pending_ban", None)
    if not p or not state.opponent or not state.my_pets:
        return False
    try:
        ct2id = {c: pid for c, pid, *_ in state.opponent}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "matchType": p["matchType"],
            "rivalUserID": p["rival"],
            "selfUserID": state.self_uid,
            "opponent": [{"catchTime": c, "id": pid, "level": lv, "hp": hp,
                          "maxHp": mx, "bag": bag}
                         for c, pid, lv, hp, mx, bag in state.opponent],
            "bannedCatchTimes": p["catchTimes"],
            "bannedIds": [ct2id.get(c, 0) for c in p["catchTimes"]],
            "myLineup": sorted(state.my_pets.keys()),
            "myLead": getattr(state, "my_lead", None),
            "myPicks": list(getattr(state, "my_picks", None) or []),
        }
        os.makedirs(os.path.dirname(_DATASET), exist_ok=True)
        with open(_DATASET, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        state.pending_ban = None
        return True
    except Exception:  # noqa: BLE001
        return False


def parse_segments_with_carry(carry, pieces, direction_filter=None):
    """把同一方向的多个分段拼起来解析，未消费的尾部留到下一轮。

    pcapng 分段是被轮转切开的，一个帧可能正好跨两个分段；
    如果每段独立 resync，跨段的帧会被丢掉。这里按方向累积缓冲再解析。
    返回 (frames, 新 carry)
    """
    from decode_capture import resync
    by_dir = {}
    for _ts, d, data in pieces:
        if direction_filter and d != direction_filter:
            continue
        by_dir.setdefault(d, []).append(data)

    frames = []
    new_carry = dict(carry)
    for d, chunks in by_dir.items():
        buf = (carry.get(d) or b"") + b"".join(chunks)
        vers = (0x31,) if d == "C" else (0x3E, 0x01)
        _off, fs, _score, meta = resync(buf, vers)
        for f in fs:
            frames.append((d, f))
        consumed = meta["consumed"] if meta else 0
        tail = buf[consumed:]
        # 尾部可能只是半帧（最多一个帧长），也可是噪声；限制上限防无限增长
        new_carry[d] = tail if len(tail) <= 256 * 1024 else b""
    return frames, new_carry


def feed_frames(state: State, frames):
    """把 (dir, Frame) 列表喂进状态机。"""
    events = [(0, d, f.header.cmd, f.body, f.header) for d, f in frames]
    feed(state, events)
    flush_pending(state)


def feed(state: State, events):
    for _ts, d, cmd, body, h in events:
        state.frames += 1
        if d == "C" and h.user_id and not state.self_uid:
            state.self_uid = h.user_id
        name = commands.name_of(cmd) or ("#%d" % cmd)
        state.recent.append("%s %s" % (d, name))
        if len(state.recent) > 12:
            state.recent = state.recent[-12:]

        if cmd == 43706 and d == "S":
            r = bags.decode_backpack_response(body)
            for g in r["groups"]:
                for p in g["pets"]:
                    state.my_pets[p["catchTime"]] = p
        elif cmd == 41635 and d == "S":
            r = bags.decode_other_pet_response(body)
            state.opponent = [(p["catchTime"], p["id"], p["level"], p["hp"],
                               p["maxHp"], p["bag"]) for p in r.get("pets", [])]
            state.opp_raw = r.get("pets", [])
        elif cmd == 45137 and d == "C" and len(body) >= 8:
            state.join_type = int.from_bytes(body[4:8], "big")
        elif cmd == 45139 and d == "C" and len(body) >= 8:
            state.match = (int.from_bytes(body[:4], "big"),
                           int.from_bytes(body[4:8], "big"))
        elif cmd == 45144 and d == "C" and len(body) == 32:
            v = [int.from_bytes(body[i * 4:i * 4 + 4], "big") for i in range(8)]
            state.bp[v[0]] = (v[1], v[2], v[3:8])
            if v[0] == 1:
                log_bp_dataset(state, [x for x in v[3:8] if x], v[1], v[2])
            elif v[0] == 2:
                state.my_lead = v[3]
            elif v[0] == 3:
                state.my_picks = [x for x in v[3:8] if x]
                flush_pending(state)      # 三步齐了，落一条完整样本
        elif cmd == 45143 and d == "S" and len(body) == 16:
            state.banned_by_rival = [int.from_bytes(body[4 + i * 4:8 + i * 4], "big")
                                     for i in range(3)]
        elif cmd == 2505 and d == "S":
            try:
                r = battle.decode_use_skill_info(body)
            except Exception:  # noqa: BLE001
                continue
            state.round = r["round"]
            for seg in r["segments"]:
                side = "我方" if seg["userID"] == state.self_uid else "对方"
                tag = "先" if seg.get("_role") == "first" else (
                    "后" if seg.get("_role") == "second" else "追")
                marks = []
                if seg["atkTimes"] == 0:
                    marks.append("MISS")
                if seg["isCrit"]:
                    marks.append("暴击")
                if seg["effectName"]:
                    marks.append(seg["effectName"])
                state.last_actions.append(
                    "R%s %s%s %s 伤害%d 剩%d/%d %s"
                    % (r["round"], tag, side, skill_name(seg["skillID"]),
                       seg["lostHP"], seg["remainHp"], seg["maxHpSelf"],
                       "/".join(marks)))
                if not state.full:
                        state.last_actions = state.last_actions[-8:]
        elif cmd == 2407 and d == "S":
            try:
                r = battle.decode_change_pet_info(body)
                state.last_actions.append("换人 → %s HP %d/%d"
                                          % (pet_name(r["petID"]), r["hp"], r["maxHp"]))
                if not state.full:
                        state.last_actions = state.last_actions[-8:]
            except Exception:  # noqa: BLE001
                pass
        elif cmd == 2506 and d == "S":
            try:
                r = battle.decode_fight_over(body)
                won = battle.fight_over_winner(r, state.self_uid)
                reason = REASON_TEXT.get(r["reason"])
                if reason is None:
                    reason = "未知原因" if r["reason"] == 0 else ("其它(%d)" % r["reason"])
                state.result = (reason, r["winnerID"], r["roundNum"], won)
            except Exception:  # noqa: BLE001
                pass


def render(state: State, out_dir, seg_count, width=78):
    lines = []
    lines.append("=" * width)
    lines.append("实时视图  段 %d  帧 %d  更新 %s" %
                 (seg_count, state.frames, time.strftime("%H:%M:%S")))
    lines.append("-" * width)
    lines.append("我方 userID: %s" % (state.self_uid or "未识别"))

    lines.append("")
    lines.append("[巅峰]")
    lines.append("  报名 fightType: %s   匹配(op,matchType): %s"
                 % (state.join_type, state.match))
    if 1 in state.bp:
        mt, rival, pets = state.bp[1]
        lines.append("  我方禁选(对手=%s): %s"
                     % (rival, ", ".join(state.label(p, True) for p in pets[:3] if p)))
    if 2 in state.bp:
        _, _, pets = state.bp[2]
        lines.append("  我方首发: %s" % state.label(pets[0]))
    if 3 in state.bp:
        _, _, pets = state.bp[3]
        lines.append("  我方出战: %s" % ", ".join(state.label(p) for p in pets if p))
    if state.banned_by_rival:
        lines.append("  对手禁我: %s"
                     % ", ".join(state.label(c) for c in state.banned_by_rival))
    if state.opponent:
        lines.append("  对手阵容(%d 只):" % len(state.opponent))
        for c, pid, lv, hp, mx, bag in state.opponent:
            lines.append("    %-16s Lv%-3d HP %4d/%-4d %s"
                         % (pet_name(pid), lv, hp, mx, bag))

    lines.append("")
    lines.append("[战斗]  当前回合: %s" % state.round)
    # 按回合号排序展示（实时流本来就是升序，离线喂历史帧时也能读得顺）
    def action_round(a):
        try:
            return int(a.split(" ", 1)[0][1:])
        except Exception:  # noqa: BLE001
            return 10 ** 6
    for a in sorted(state.last_actions, key=action_round):
        lines.append("  " + a)
    if state.result:
        reason, winner, rnd, won = state.result
        verdict = {True: "我方胜", False: "我方负", None: "不判胜负"}[won]
        lines.append("  结果: %s  winnerID=%d  回合数=%d  → %s"
                     % (reason, winner, rnd, verdict))

    # ---- BP 建议（有对手阵容 + 我方精灵时才给）----
    if state.opponent and state.my_pets:
        try:
            import bp_advisor as bpa
            opp = [{"id": pid, "catchTime": c, "level": lv, "hp": hp, "maxHp": mx}
                   for c, pid, lv, hp, mx, _bag in state.opponent]
            # 用 41635 的完整字段（若抓到过原始 pets 就更好；这里用精简版兜底）
            if state.opp_raw:
                opp = state.opp_raw
            mine = list(state.my_pets.values())
            already = set(state.bp.get(1, (0, 0, []))[2]) if 1 in state.bp else set()
            adv = bpa.advise(opp, mine)
            if not adv.get("error"):
                lines.append("")
                lines.append("[BP 建议] 历史风险为主，属性启发式兜底")
                for i, b in enumerate(adv["bans"], 1):
                    mark = "  (已禁)" if b["catchTime"] in already else ""
                    if b.get("has_risk"):
                        hist = "历史%d场 胜%d负%d 阵亡%d" % (
                            b["risk_records"], b["risk_wins"],
                            b["risk_losses"], b["risk_deaths"])
                    else:
                        hist = "无历史对局"
                    lines.append("  %d) 禁 %-14s %-8s %s%s"
                                 % (i, b["name"], b["types"], hist, mark))
                if adv.get("start") and 2 not in state.bp:
                    lines.append("  建议首发: %s（%s，速度 %d）"
                                 % (adv["start"]["name"], adv["start"]["types"],
                                    adv["start"]["spe"]))
                # 三个独立的「首发」信号（实测都不足以预测，所以并列展示）
                try:
                    my_banned_ids = []
                    if state.banned_by_rival:
                        ct2id = {c: pid for c, pid, *_ in state.opponent}
                        my_banned_ids = [ct2id.get(c, 0) for c in state.banned_by_rival]
                    sig = bpa.start_signals(opp, mine, my_banned_ids)
                    hist = "、".join("%s(%d场%.0f%%)" % (h["name"], h["games"],
                                                        h["winrate"] * 100)
                                    for h in sig["history"][:3])
                    lines.append("  [首发信号] 历史最常: %s" % (hist or "无数据"))
                    tail = []
                    if sig.get("bpini"):
                        tail.append("BP.ini=%s" % sig["bpini"])
                    if sig.get("heuristic"):
                        tail.append("启发式=%s" % sig["heuristic"])
                    if tail:
                        lines.append("             " + "  ".join(tail))
                except Exception:  # noqa: BLE001
                    pass
        except Exception as e:  # noqa: BLE001
            lines.append("  [BP 建议不可用] %s" % e)

    lines.append("")
    lines.append("[最近命令] " + " | ".join(state.recent[-10:]))
    lines.append("=" * width)
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="实时助手（增量解析 pcapng 分段）")
    ap.add_argument("--dir", default=r"C:\pkttail\out")
    ap.add_argument("--port", type=int, default=1201)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--snapshot", default="",
                    help="把当前视图同时写到这个文件（例如用记事本盯着看）")
    args = ap.parse_args(argv)

    state = State()
    seen = set()
    seg_count = 0
    carry = {"C": b"", "S": b""}
    if not os.path.isdir(args.dir):
        print("目录不存在：%s\n请先运行 tools\\collect\\start_live.ps1 启动采集" % args.dir,
              file=sys.stderr)
        return 2

    try:
        while True:
            files = sorted(glob.glob(os.path.join(args.dir, "seg_*.pcapng")))
            for f in files:
                if f in seen:
                    continue
                seen.add(f)
                try:
                    pieces = read_pcapng(f, args.port)
                except Exception as e:  # noqa: BLE001
                    print("[warn] 解析 %s 失败: %s" % (os.path.basename(f), e),
                          file=sys.stderr)
                    continue
                seg_count += 1
                frames, carry = parse_segments_with_carry(carry, pieces)
                feed_frames(state, frames)
            sys.stdout.write("\033[2J\033[H")      # 清屏
            view = render(state, args.dir, seg_count)
            print(view)
            if args.snapshot:
                try:
                    with open(args.snapshot, "w", encoding="utf-8") as fh:
                        fh.write(view + "\n")
                except OSError:
                    pass
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n退出（采集仍在后台跑；要停请创建 C:\\pkttail\\stop.flag）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
