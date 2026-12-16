# -*- coding: utf-8 -*-
"""6v6 策略 v2 离线评估：对比旧策略 vs v2（禁宠威胁 / minimax 首发 / 覆盖选人）。
不联网。使用 1_58 数据库随机生成 12 只我方 + 12 只对手（100 级）。
"""
import random
import statistics
import sys

sys.path.insert(0, r"E:\seer研究室\work")
import battle_policy as BP  # noqa: E402
from bp_strategy_eval import build_mock, best_damage, advantage  # noqa: E402

TRIALS = 300


def main():
    pol = BP.get_policy()
    rng = random.Random(20261201)
    modes = [(6, 3, "6v6"), (3, 2, "3v3")]
    for need, bans_n, name in modes:
        adv_old = adv_new = 0.0
        ban_old = ban_new = 0.0
        lead_old = lead_new = 0.0
        better_ban = better_lead = better_adv = 0
        for _ in range(TRIALS):
            our = build_mock(pol, rng, 12)
            opp = build_mock(pol, rng, 12)
            opp_attrs = [pol.attr_of(q["id"]) for q in opp]
            our_by = {p["catchTime"]: p for p in our}
            opp_by = {q["catchTime"]: q for q in opp}

            # 对手先禁我方：按强度
            opp_bans = {p["catchTime"] for p in
                        sorted(our, key=pol.pet_score, reverse=True)[:bans_n]}

            # 旧策略
            old_bans = [q["catchTime"] for q in opp[:bans_n]]
            old_team_ct = pol.select_team(our, opp_attrs, need, exclude=opp_bans)
            old_team = [our_by[c] for c in old_team_ct if c in our_by]
            old_lead = old_team[0]["catchTime"] if old_team else 0
            old_lead_pet = our_by.get(old_lead)

            # v2：先预选（用于评估威胁）→ v2 禁宠 → v2 选人 → minimax 首发
            pre = pol.select_team(our, opp_attrs, need + 2) or []
            pre_pets = [our_by[c] for c in pre if c in our_by]
            v2_bans = pol.select_bans_v2(opp, pre_pets, bans_n)
            opp_after = [q for q in opp if q["catchTime"] not in set(v2_bans)]
            v2_team_ct = pol.select_team_v2(our, opp_after, need, exclude=opp_bans)
            v2_team = [our_by[c] for c in v2_team_ct if c in our_by]
            if len(v2_team) < need:
                for c in old_team_ct:
                    if c not in v2_team_ct:
                        v2_team.append(our_by[c])
                    if len(v2_team) >= need:
                        break
            v2_lead = pol.minimax_lead(v2_team, opp_after)
            v2_lead_pet = our_by.get(v2_lead)

            opp_team_old = [q for q in opp if q["catchTime"] not in set(old_bans)]
            opp_team_new = opp_after

            a_old = advantage(pol, old_team, opp_team_old)
            a_new = advantage(pol, v2_team, opp_team_new)
            adv_old += a_old
            adv_new += a_new
            better_adv += a_new > a_old

            def threat_of(banned_ct, team):
                tot = 0.0
                for ct in banned_ct:
                    q = opp_by.get(ct)
                    if not q:
                        continue
                    tot += statistics.mean(
                        best_damage(pol, q, pol.attr_of(p["id"])) for p in team) if team else 0
                return tot

            t_old = threat_of(old_bans, old_team)
            t_new = threat_of(v2_bans, v2_team)
            ban_old += t_old
            ban_new += t_new
            better_ban += t_new > t_old

            def lead_worst(lead_pet, opp_team):
                if not lead_pet or not opp_team:
                    return 1.0
                pa = pol.attr_of(lead_pet["id"])
                worst = 0.0
                for q in opp_team:
                    qa = pol.attr_of(q["id"])
                    atk = best_damage(pol, lead_pet, qa)
                    opp_atk = best_damage(pol, q, pa)
                    ratio = (atk + 1.0) / (opp_atk + 1.0)
                    worst = max(worst, 1.0 / max(ratio, 0.05))
                return worst

            w_old = lead_worst(old_lead_pet, opp_team_old)
            w_new = lead_worst(v2_lead_pet, opp_team_new)
            lead_old += w_old
            lead_new += w_new
            better_lead += w_new < w_old

        print("== %s（need=%d bans=%d trials=%d）" % (name, need, bans_n, TRIALS))
        print("  阵容优势比  old=%.3f  v2=%.3f  (+%.1f%%, v2更优 %d%%)" % (
            adv_old / TRIALS, adv_new / TRIALS,
            (adv_new / max(1e-9, adv_old) - 1) * 100, better_adv * 100 // TRIALS))
        print("  禁宠威胁值  old=%.1f  v2=%.1f  (+%.1f%%, v2更优 %d%%)" % (
            ban_old / TRIALS, ban_new / TRIALS,
            (ban_new / max(1e-9, ban_old) - 1) * 100, better_ban * 100 // TRIALS))
        print("  首发最坏比  old=%.3f  v2=%.3f  (-%.1f%%, v2更优 %d%%)" % (
            lead_old / TRIALS, lead_new / TRIALS,
            (1 - lead_new / max(1e-9, lead_old)) * 100, better_lead * 100 // TRIALS))
        print()


if __name__ == "__main__":
    main()
