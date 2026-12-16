# -*- coding: utf-8 -*-
"""对局回放决策差分：用历史 session 日志重建每回合状态，比较“实际出招”与“新策略排序”。

输出：
  - 出招命中率（实际选择=策略第一名的比例）
  - 低效出招（克制倍率<0.75）次数
  - 存在更好选择（新策略第一优于实际选择 ≥15%）的回合数
  - 换宠相关：我方阵亡次数、换宠次数
"""
import os
import re
import sys

WORK = r"E:\seer研究室\work"
for _p in (WORK, r"E:\seer研究室\客户端协议分析-2026-11-15\tools", r"C:\pktcap", r"C:\pktcap\client"):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)

import battle_policy as BP  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

try:
    from seerproto import battle as SEER_BATTLE  # noqa: E402
except Exception:  # noqa: BLE001
    SEER_BATTLE = None

_TS = re.compile(r"^\[(\d\d:\d\d:\d\d)\]")
_BODY = re.compile(r"body=([0-9a-fA-F]+)")
_SKILL = re.compile(r"skill=([0-9A-F]+)")
_PET = re.compile(r"pet=([0-9A-F]+)")
_OPPLINE = re.compile(r"对手宠物 \d+: \[(.*?)\]")


def load_init(uid):
    p = os.path.join(WORK, "init_%s.bin" % uid)
    try:
        _e, pets = parse_pet_segments(open(p, "rb").read())
    except OSError:
        return {}
    return {q["catchTime"]: q for q in pets}


def analysis(files):
    pol = BP.get_policy()
    battles = []          # list of dict
    cur = None
    cur_uid = None
    inits = {}
    for fp in files:
        try:
            lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for raw in lines:
            m = _TS.match(raw.strip())
            if not m:
                continue
            ts = m.group(1)
            rest = raw.strip()[m.end():].strip()
            um = re.search(r"uid=(\d+)", rest)
            if um:
                cur_uid = um.group(1)
            if "匹配成功" in rest:
                cur = {"uid": cur_uid, "start": ts, "opp": None, "opp_pets": {},
                       "turns": [], "result": None, "our_pets": {},
                       "invalid": 0, "switches": 0, "deaths": 0}
                om = re.search(r"opp=([0-9A-F]{8})", rest)
                if om:
                    cur["opp"] = om.group(1)
                battles.append(cur)
                continue
            if cur is None:
                continue
            om = _OPPLINE.search(rest)
            if om:
                for ct_s, sp_s in re.findall(r"([0-9A-F]{8})\(种([0-9A-F]{4})\)", om.group(1)):
                    cur["opp_pets"][int(ct_s, 16)] = int(sp_s, 16)
                continue
            if "🏁 战斗结束" in rest:
                rm = re.search(r"result=\{(.*?)\}", rest)
                if rm:
                    try:
                        cur["result"] = eval("{" + rm.group(1) + "}",
                                             {"true": True, "false": False})
                    except Exception:              # noqa: BLE001
                        pass
                cur = None
                continue
            if "2505 回合结算" in rest and SEER_BATTLE:
                bm = _BODY.search(rest)
                if not bm:
                    continue
                try:
                    body = bytes.fromhex(bm.group(1))
                    d = SEER_BATTLE.decode_use_skill_info(body) or {}
                except Exception:                  # noqa: BLE001
                    continue
                for seg in d.get("segments") or []:
                    ct = seg.get("petcatchtime") or 0
                    try:
                        uid5 = int(seg.get("userID") or 0)
                    except Exception:              # noqa: BLE001
                        uid5 = 0
                    try:
                        myuid = int(cur["uid"]) if cur["uid"] else 0
                    except ValueError:
                        myuid = 0
                    if myuid and uid5 == myuid:
                        cur["our_pets"][ct] = {"hp": seg.get("remainHp"),
                                               "max": seg.get("maxHp"),
                                               "skill": seg.get("skillID") or 0}
                        if (seg.get("skillID") or 0) == 0 and (seg.get("remainHp") or 0) <= 0:
                            cur["deaths"] += 1
                    else:
                        if seg.get("remainHp") is not None:
                            cur.setdefault("opp_active", ct)
                continue
            if "服务端判定技能" in rest and "无效" in rest:
                cur["invalid"] += 1
                continue
            if "λ 换宠" in rest and "C2S 2407" in rest:
                cur["switches"] += 1
                continue
            if "→ C2S 2405 skill=" in rest:
                sm = _SKILL.search(rest)
                pm = _PET.search(rest)
                if sm and pm:
                    cur["turns"].append({"ct": int(pm.group(1), 16),
                                         "skill": int(sm.group(1), 16)})
                continue
    # 评估
    rows = []
    for b in battles:
        uid = b["uid"] or ""
        if uid not in inits:
            inits[uid] = load_init(uid) if uid else {}
        pets_map = inits.get(uid) or {}
        opp_active = None
        turns_eval = []
        for t in b["turns"]:
            pet = pets_map.get(t["ct"])
            if not pet:
                continue
            opp_sp = b.get("opp_active") or 0
            opp_attr = pol.attr_of(opp_sp) if opp_sp else ""
            try:
                ranked = pol.ranked_skills(pet, opp_sp, ctx=None) or []
            except Exception:                  # noqa: BLE001
                ranked = []
            if not ranked:
                continue
            sids = [r[0] for r in ranked]
            actual = t["skill"]
            rank_pos = sids.index(actual) if actual in sids else -1
            mv = pol.moves.get(actual) or {}
            f = pol.factor(mv.get("type_name") or "", opp_attr) if opp_attr else 1.0
            top_score = ranked[0][2] if ranked else 0
            act_score = next((r[2] for r in ranked if r[0] == actual), 0)
            better = (rank_pos > 0 and top_score - act_score >= 15.0)
            turns_eval.append({"rank": rank_pos, "factor": f, "better": better,
                               "actual": actual})
        if not turns_eval:
            continue
        n = len(turns_eval)
        won = None
        if b["result"]:
            won = b["result"].get("won")
        rows.append({
            "start": b["start"], "uid": uid, "opp": b["opp"], "won": won,
            "turns": n,
            "top1": sum(1 for x in turns_eval if x["rank"] == 0),
            "low_eff": sum(1 for x in turns_eval if x["factor"] < 0.75),
            "better": sum(1 for x in turns_eval if x["better"]),
            "invalid": b["invalid"], "switches": b["switches"],
            "deaths": b["deaths"],
        })
    return rows


def main():
    files = sys.argv[1:] or [
        os.path.join(WORK, "logs", f) for f in sorted(os.listdir(os.path.join(WORK, "logs")))
        if f.startswith("session_") and f.endswith(".log")
    ] if os.path.isdir(os.path.join(WORK, "logs")) else []
    files = [f for f in files if os.path.isfile(f)]
    if not files:
        print("未找到日志")
        return 1
    rows = analysis(files)
    print("可评估对局:", len(rows))
    if not rows:
        return 0
    tot = lambda k: sum(r[k] for r in rows)  # noqa: E731
    print("总回合: %d | 策略首选命中: %d (%.0f%%) | 低效出招: %d (%.0f%%) | 有更优选择: %d (%.0f%%)"
          % (tot("turns"), tot("top1"), 100.0 * tot("top1") / tot("turns"),
             tot("low_eff"), 100.0 * tot("low_eff") / tot("turns"),
             tot("better"), 100.0 * tot("better") / tot("turns")))
    print("无效技能:", tot("invalid"), "换宠:", tot("switches"), "阵亡:", tot("deaths"))
    md = ["# 回放决策差分", "",
          "| 时间 | uid | opp | 回合 | 首选命中 | 低效出招 | 有更优选择 | 无效 | 换宠 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append("| %s | %s | %s | %d | %d | %d | %d | %d | %d |"
                  % (r["start"], r["uid"] or "-", r["opp"] or "-", r["turns"],
                     r["top1"], r["low_eff"], r["better"], r["invalid"], r["switches"]))
    text = "\n".join(md)
    out = os.path.join(WORK, "战报", "回放差分_%s.md" % os.path.basename(files[-1]).replace(
        "session_", "").replace(".log", ""))
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "w", encoding="utf-8").write(text)
        print("已保存:", out)
    except OSError as e:
        print("保存失败:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
