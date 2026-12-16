# -*- coding: utf-8 -*-
"""用真实对手阵容 + 真实我方阵容 离线评估 BP 策略（旧 vs 新）。

输入：
  real_opp_rosters.json（历史日志提取的对手 species 阵容）
  our_roster_<uid>.json（真实账号宠物清单，含 skills）
输出：控制台对比表 + bp_real_eval.json
"""
import json
import os
import statistics
import sys

sys.path.insert(0, r"E:\seer研究室\work")
import battle_policy as BP  # noqa: E402

WORK = r"E:\seer研究室\work"
UID = int(os.environ.get("EVAL_UID", "918384667"))


def move_damage_proxy(pol, move_id, def_attr):
    mv = pol.moves.get(int(move_id)) or {}
    power = mv.get("power") or 0
    if power <= 0:
        return 0.0
    f = pol.factor(mv.get("type_name") or "", def_attr)
    acc = (mv.get("accuracy") or 100) / 100.0
    return power * f * acc


def best_damage(pol, pet, target_attr):
    return max((move_damage_proxy(pol, sid, target_attr)
                for sid in (pet.get("skills") or [])), default=0.0)


def advantage(pol, our_team, opp_team):
    if not our_team or not opp_team:
        return 1.0
    off = [statistics.mean(best_damage(pol, p, pol.attr_of(q["species"]))
                           for q in opp_team) for p in our_team]
    defn = [statistics.mean(best_damage(pol, q, pol.attr_of(p["id"]))
                            for p in our_team) for q in opp_team]
    return (statistics.mean(off) + 1.0) / (statistics.mean(defn) + 1.0)


def old_pick(pol, pets, need, exclude_ct):
    ordered = sorted(pets, key=pol.pet_score, reverse=True)
    return [p for p in ordered if p["catchTime"] not in exclude_ct][:need]


def main():
    pol = BP.get_policy()
    rosters = json.load(open(os.path.join(WORK, "real_opp_rosters.json"), encoding="utf-8"))
    our_path = os.path.join(WORK, "our_roster_%d.json" % UID)
    if not os.path.exists(our_path):
        print("缺少我方阵容:", our_path)
        return 1
    our = json.load(open(our_path, encoding="utf-8"))
    print("真实对手阵容 %d 个；我方阵容 %d 只（uid=%d）" % (len(rosters), len(our), UID))

    rows = []
    for roster in rosters:
        mode = roster.get("mode", 1)
        need, bans_n = (3, 2) if mode == 1 else (6, 3)
        opp = [{"species": p["species"], "catchTime": p["catchTime"]}
               for p in roster["pets"]]
        opp_attrs = [pol.attr_of(q["species"]) for q in opp]
        our_attrs = [pol.attr_of(p["id"]) for p in our]
        # 旧：按强度选人；禁对手列表前 N
        old_bans = opp[:bans_n]
        old_bans_ct = {q["catchTime"] for q in old_bans}
        picks_old = old_pick(pol, our, need, set())
        # 新：预选→威胁禁→按禁后属性选人（与 flash_bot 一致）
        try:
            pre = pol.select_team(our, opp_attrs, 6)
        except Exception:
            pre = []
        by_ct = {p["catchTime"]: p for p in our}
        pre_attrs = [pol.attr_of(by_ct[ct]["id"]) for ct in pre if ct in by_ct]
        new_bans_ct = set()
        try:
            new_bans_ct = set(pol.select_bans(opp, pre_attrs, bans_n))
        except Exception:
            pass
        opp_after = [pol.attr_of(q["species"]) for q in opp
                     if q["catchTime"] not in new_bans_ct] or opp_attrs
        try:
            picks_new_ct = pol.select_team(our, opp_after, need)
        except Exception:
            picks_new_ct = []
        picks_new = [by_ct[ct] for ct in picks_new_ct if ct in by_ct]
        if len(picks_new) < need:
            for p in old_pick(pol, our, need, set()):
                if p not in picks_new:
                    picks_new.append(p)
                if len(picks_new) >= need:
                    break
        opp_team_old = [q for q in opp if q["catchTime"] not in old_bans_ct]
        opp_team_new = [q for q in opp if q["catchTime"] not in new_bans_ct]
        a_old = advantage(pol, picks_old, opp_team_old)
        a_new = advantage(pol, picks_new, opp_team_new)
        rows.append({"file": roster.get("file"), "mode": mode,
                     "adv_old": round(a_old, 4), "adv_new": round(a_new, 4),
                     "old_picks": [p["id"] for p in picks_old],
                     "new_picks": [p["id"] for p in picks_new]})
        print("  %-32s mode=%d  adv old=%.3f new=%.3f  %s"
              % (roster.get("file", "?")[:32], mode, a_old, a_new,
                 "↑" if a_new > a_old else "↓"))
    if rows:
        ao = statistics.mean(r["adv_old"] for r in rows)
        an = statistics.mean(r["adv_new"] for r in rows)
        better = sum(1 for r in rows if r["adv_new"] > r["adv_old"])
        print("\n平均优势比: old=%.3f new=%.3f（%+.1f%%），新策略更优 %d/%d"
              % (ao, an, (an / max(1e-9, ao) - 1) * 100, better, len(rows)))
        json.dump(rows, open(os.path.join(WORK, "bp_real_eval.json"), "w",
                             encoding="utf-8"), ensure_ascii=False, indent=1)
        print("明细 → bp_real_eval.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
