# -*- coding: utf-8 -*-
"""离线 AI 回放评估器 v2（v1.4.9 AI 引擎配套工具）。

对每一回合，用“上一回合结算后的状态”评估 AI 决策，再和“本回合实际动作”对比：
- 选技：实际技能在 AI 排序中的名次（Top1/Top3），速度加权是否改变 Top1
- 联防/换手：AI 是否建议换人；与实际换人（排除被迫换人）/接下来 2 回合阵亡对比
- 阈值敏感性：value 阈值 10/14/18/22/26/30 的触发次数与精度

限制：
- 技能池用账号历史使用过的技能近似，非完整配招；
- 速度观测样本不足时用基础速度估算（仅趋势）；
- 回合血量是结算后快照，状态为近似；
- 只看有 turns 的对局。
"""
import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict

WORK = os.path.dirname(os.path.abspath(__file__))
if WORK not in sys.path:
    sys.path.insert(0, WORK)

PARSED = os.path.join(WORK, "admin_cache", "parsed.json")
OUT_JSON = os.path.join(WORK, "offline_ai_eval.json")
OUT_MD = os.path.join(WORK, "offline_ai_eval_report.md")


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _hp(val):
    try:
        s = str(val or "")
        if "/" in s:
            a, b = s.split("/", 1)
            return int(a), int(b)
    except (TypeError, ValueError):
        pass
    return None, None


def _sk(val):
    try:
        s = str(val or "").strip().lower()
        if s and s not in ("0", "0000"):
            return int(s, 16)
    except (TypeError, ValueError):
        pass
    return 0


def build_movesets(battles):
    ms = defaultdict(lambda: defaultdict(Counter))
    for b in battles:
        uid = str(b.get("uid") or "")
        for t in (b.get("turns") or []):
            sp = _int(t.get("my_sp"))
            sk = _sk(t.get("sk"))
            if sp and sk:
                ms[uid][sp][sk] += 1
    return ms


def parse_states(b):
    out = []
    for t in (b.get("turns") or []):
        cur, mx = _hp(t.get("my_hp"))
        oc, omx = _hp(t.get("opp_hp"))
        out.append({
            "ct": str(t.get("my") or ""),
            "sp": _int(t.get("my_sp")),
            "cur": cur, "mx": mx,
            "opp_sp": _int(t.get("opp_sp")),
            "opp_cur": oc, "opp_mx": omx,
            "sk": _sk(t.get("sk")),
            "r": _int(t.get("r")),
        })
    return out


def replay(battles, policy, movesets, account_filter="",
           hp_thr=0.65):
    rows, per_battle = [], []
    for b in battles:
        uid = str(b.get("uid") or "")
        if account_filter and uid != account_filter:
            continue
        states = parse_states(b)
        if len(states) < 4:
            continue
        n = 3 if str(b.get("mode") or "") == "3v3" else 6
        team = []
        for x in (b.get("my_species") or []):
            sp = _int(x)
            if sp and sp not in team:
                team.append(sp)
        if len(team) < 2:
            team = []
            for st in states:
                if st["sp"] and st["sp"] not in team:
                    team.append(st["sp"])
        team = team[:n]
        if len(team) < 2:
            continue
        dead = set()
        hp_seen = {}
        battle_rows = []

        def _pet(x):
            _cnt = (movesets.get(uid) or {}).get(x)
            sk_list = ([s for s, _c in _cnt.most_common(5)]
                       if hasattr(_cnt, "most_common") else [])
            return {"id": x, "catchTime": x, "skills": sk_list}

        for idx in range(1, len(states)):
            prev, cur = states[idx - 1], states[idx]
            if prev["sp"] and prev["mx"] and prev["cur"] == 0:
                dead.add(prev["sp"])
            sp, opp_sp = prev["sp"], prev["opp_sp"]
            if not sp or not opp_sp:
                continue
            for _st in (prev, cur):
                if _st.get("sp") and _st.get("mx") and _st.get("cur") is not None:
                    hp_seen[_st["sp"]] = max(
                        0.0, min(1.0, float(_st["cur"]) / float(_st["mx"])))
            active = _pet(sp)
            bench = [_pet(x) for x in team if x != sp and x not in dead]
            forced = bool(prev["mx"] and prev["cur"] == 0)
            actual_switch = bool(prev["ct"] and cur["ct"] and
                                 cur["ct"] != prev["ct"])
            hp_ratio = ((float(prev["cur"]) / float(prev["mx"]))
                        if (prev["cur"] is not None and prev["mx"]) else 1.0)
            mkt_bad = False
            try:
                oa, ma = policy.attr_of(opp_sp), policy.attr_of(sp)
                f_out = policy.factor(ma, oa)
                f_in = policy.factor(oa, ma)
                mkt_bad = (f_out < 0.85 or f_in >= 1.5)
            except Exception:              # noqa: BLE001
                pass
            ai = None
            ai_switch = False
            eligible = bool(bench and hp_ratio < hp_thr)
            if eligible:
                try:
                    _opp_r = 1.0
                    try:
                        if prev.get("opp_cur") is not None and prev.get("opp_mx"):
                            _opp_r = max(0.0, min(1.0, float(prev["opp_cur"])
                                                / float(prev["opp_mx"])))
                    except (TypeError, ValueError):
                        _opp_r = 1.0
                    ai = policy.evaluate_switch(
                        bench, active, opp_sp, speeds=None, exclude=(sp,),
                        hp_map={k: v for k, v in hp_seen.items() if k != sp},
                        active_hp_ratio=hp_ratio, opp_hp_ratio=_opp_r)
                    need = max(18.0, 0.18 * max(1.0, ai.get("stay") or 0))
                    ai_switch = bool(ai.get("value", 0) >= need and mkt_bad)
                except Exception:          # noqa: BLE001
                    ai = None
            # 接下来 2 回合内阵亡
            died_soon = False
            for st2 in states[idx:idx + 3]:
                if st2["sp"] == sp and st2["mx"] and st2["cur"] == 0:
                    died_soon = True
                    break
            # 选技评估（本回合实际技能）
            sk_now = cur["sk"]
            rank = None
            ranked_n = 0
            top1 = 0
            top1_speed = 0
            base_edge = 0
            if (not actual_switch and sk_now
                    and ((movesets.get(uid) or {}).get(sp))):
                try:
                    r0 = policy.ranked_skills(active, opp_sp, ctx=None)
                    ranked_n = len(r0)
                    ids0 = [x[0] for x in r0]
                    top1 = ids0[0] if ids0 else 0
                    if sk_now in ids0:
                        rank = ids0.index(sk_now) + 1
                    try:
                        import speed_data as SD
                        _myb, _opb = SD.base_speed(sp), SD.base_speed(opp_sp)
                        base_edge = 1 if _myb > _opb else (-1 if _myb < _opb else 0)
                    except Exception:      # noqa: BLE001
                        base_edge = 0
                    r1 = policy.ranked_skills(active, opp_sp,
                                              ctx={"speed_edge": base_edge})
                    top1_speed = r1[0][0] if r1 else 0
                except Exception:          # noqa: BLE001
                    pass
            rec = {"uid": uid, "ts": b.get("ts"), "mode": b.get("mode"),
                   "turn": prev["r"], "sp": sp, "opp_sp": opp_sp,
                   "hp_ratio": round(hp_ratio, 3), "mkt_bad": mkt_bad,
                   "eligible": eligible, "forced": forced,
                   "actual_switch": actual_switch,
                   "ai_switch": ai_switch,
                   "ai_value": (ai or {}).get("value"),
                   "ai_stay": (ai or {}).get("stay"),
                   "died_soon": died_soon, "skill": sk_now,
                   "rank": rank, "ranked_n": ranked_n,
                   "top1": top1, "top1_speed": top1_speed,
                   "base_edge": base_edge, "won": bool(b.get("won"))}
            rows.append(rec)
            battle_rows.append(rec)
        if battle_rows:
            per_battle.append({"ts": b.get("ts"), "uid": uid,
                               "mode": b.get("mode"),
                               "won": bool(b.get("won")),
                               "records": len(battle_rows)})
    return rows, per_battle


def summarize(rows, per_battle):
    games = max(1, len(per_battle))
    elig = [r for r in rows if r.get("eligible") and r.get("ai_value") is not None]
    ai_trig = [r for r in elig if r.get("ai_switch")]
    forced_sw = [r for r in rows if r.get("forced") and r.get("actual_switch")]
    actual_sw = [r for r in rows if r.get("actual_switch") and not r.get("forced")]
    # 可比较的实际换人：非被迫 + 当时 HP<65% + 被克制
    cmp_sw = [r for r in actual_sw if r.get("eligible") and r.get("mkt_bad")]
    aligned = [r for r in ai_trig if r.get("actual_switch")]
    saved = [r for r in ai_trig if r.get("died_soon") and not r.get("actual_switch")]
    good = aligned + saved
    recall_num = [r for r in cmp_sw if r.get("ai_switch")]
    sk_rows = [r for r in rows if r.get("rank") and r.get("ranked_n")]
    top1 = sum(1 for r in sk_rows if r["rank"] == 1)
    top3 = sum(1 for r in sk_rows if r["rank"] <= 3)
    agree = sum(1 for r in sk_rows if r.get("top1") == r.get("skill"))
    speed_changed = sum(1 for r in sk_rows
                        if r.get("top1_speed") and r.get("top1")
                        and r["top1_speed"] != r["top1"])
    rank_hist = Counter(r["rank"] for r in sk_rows if r.get("rank"))
    sens = []
    for tv in (10.0, 14.0, 18.0, 22.0, 26.0, 30.0):
        sig = [r for r in elig if r.get("mkt_bad")
               and float(r.get("ai_value") or 0) >=
               max(tv, 0.18 * max(1.0, float(r.get("ai_stay") or 0)))]
        good2 = [r for r in sig
                 if r.get("actual_switch") or r.get("died_soon")]
        sens.append({"trigger_value": tv, "signals": len(sig),
                     "per_game": round(len(sig) / games, 2),
                     "proxy_precision": round(100.0 * len(good2) / len(sig), 1)
                     if sig else 0.0})
    return {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "battles": len(per_battle), "turns": len(rows),
        "accounts": len({r["uid"] for r in rows}),
        "modes": dict(Counter(r["mode"] for r in rows)),
        "switch": {
            "eligible": len(elig),
            "ai_switch_signals": len(ai_trig),
            "per_game": round(len(ai_trig) / games, 2),
            "actual_switch_events": len(actual_sw),
            "forced_switches": len(forced_sw),
            "comparable_actual_switches": len(cmp_sw),
            "aligned": len(aligned), "saved_by_ai": len(saved),
            "proxy_precision": round(100.0 * len(good) / len(ai_trig), 1)
            if ai_trig else 0.0,
            "recall": round(100.0 * len(recall_num) / len(cmp_sw), 1)
            if cmp_sw else 0.0,
            "threshold_sensitivity": sens,
        },
        "skills": {
            "evaluated": len(sk_rows),
            "actual_rank_top1": round(100.0 * top1 / max(1, len(sk_rows)), 1),
            "actual_rank_top3": round(100.0 * top3 / max(1, len(sk_rows)), 1),
            "ai_top1_agree": round(100.0 * agree / max(1, len(sk_rows)), 1),
            "speed_ctx_changes_top1": round(100.0 * speed_changed / max(1, len(sk_rows)), 1),
            "rank_hist": dict(sorted(rank_hist.items())),
        },
    }


def to_markdown(res):
    sw, sk = res["switch"], res["skills"]
    lines = [
        "# 离线 AI 回放评估报告", "",
        "> 生成时间：%s" % res["generated"],
        "> 数据：%d 局 / %d 回合 / %d 个账号（%s）" % (
            res["battles"], res["turns"], res["accounts"],
            "、".join("%s×%d" % (k, v) for k, v in
                     sorted(res["modes"].items(), key=lambda x: -x[1]))),
        "",
        "## 一、联防/换手 AI", "",
        "| 指标 | 数值 |", "|---|---|",
        "| 可评估回合（HP<65%% + 有场下） | %d |" % sw["eligible"],
        "| AI 建议换人 | %d 次（%.2f 次/局） |"
        % (sw["ai_switch_signals"], sw["per_game"]),
        "| 实际换人（非被迫） | %d 次 |" % sw["actual_switch_events"],
        "| 被迫换人（宠物已阵亡） | %d 次 |" % sw["forced_switches"],
        "| 可比较实际换人（HP<65%%+被克制） | %d 次 |"
        % sw["comparable_actual_switches"],
        "| AI 与实际换人对齐 | %d 次 |" % sw["aligned"],
        "| AI 建议换人且原宠 2 回合内阵亡（避免送死） | %d 次 |"
        % sw["saved_by_ai"],
        "| 精度代理（对齐+避免送死）/ 建议次数 | %.1f%% |"
        % sw["proxy_precision"],
        "| 召回（可比较实际换人中 AI 也建议） | %.1f%% |" % sw["recall"],
        "", "### 阈值敏感性（客户端当前：value ≥ max(18, 18% 留场分)）", "",
        "| 阈值(value) | 触发次数 | 次/局 | 精度代理 |", "|---|---|---|---|",
    ]
    for s in sw["threshold_sensitivity"]:
        lines.append("| %.0f | %d | %.2f | %.1f%% |"
                     % (s["trigger_value"], s["signals"],
                        s["per_game"], s["proxy_precision"]))
    lines += [
        "", "## 二、选技评估", "",
        "| 指标 | 数值 |", "|---|---|",
        "| 可评估回合 | %d |" % sk["evaluated"],
        "| 实际技能在 AI 排序中 Top1 | %.1f%% |" % sk["actual_rank_top1"],
        "| 实际技能在 AI 排序中 Top3 | %.1f%% |" % sk["actual_rank_top3"],
        "| AI Top1 与实际一致 | %.1f%% |" % sk["ai_top1_agree"],
        "| 速度加权改变 Top1（基础速度估算） | %.1f%% |"
        % sk["speed_ctx_changes_top1"],
        "", "## 三、说明与限制", "",
        "- 只回放有逐回合数据的对局（旧日志不参与）；",
        "- 技能池用账号历史使用过的技能近似，非完整配招；",
        "- 当前速度样本为 0，速度加权用基础速度估算，仅作趋势参考；",
        "- 回合血量是结算后快照，回放状态为近似；",
        "- 精度代理用“建议换人后实际也换/原宠 2 回合内阵亡”近似，不等同真实收益；",
        "- 被迫换人依赖日志里交换前 hp=0 的记录，旧日志常缺失，因此 forced_switches 可能偏低（0 不代表没有）；",
        "- 速度原始样本不足时，速度加权结论不可靠，需等 v1.4.8+ 客户端积累样本后重跑。",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not os.path.isfile(PARSED):
        print("找不到 parsed.json：", PARSED)
        return 1
    data = json.load(open(PARSED, encoding="utf-8"))
    battles = [b for b in (data.get("battles") or [])
               if isinstance(b, dict) and (b.get("turns") or [])]
    import battle_policy as BP
    policy = BP.get_policy()
    movesets = build_movesets(battles)
    rows, per_battle = replay(battles, policy, movesets,
                              account_filter=args.uid)
    res = summarize(rows, per_battle)
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump({"summary": res, "rows": rows}, fh, ensure_ascii=False,
                  indent=1)
    with open(OUT_MD, "w", encoding="utf-8") as fh:
        fh.write(to_markdown(res))
    print("报告：", OUT_MD)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
