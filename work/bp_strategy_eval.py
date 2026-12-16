# -*- coding: utf-8 -*-
"""BP 策略离线评估：旧策略（按强度选人/按顺序禁宠） vs 新策略（属性克制选人 + 威胁度禁宠）。

不联网、不占账号；用当前 1_58 数据库随机生成我方/对手 12 只宠物（随机种族、随机技能），
模拟 3v3（禁 2 选 3）与 6v6（禁 3 选 6），对比：
  - 出战阵容的攻防优势比 advantage = 我方期望伤害 / 对方期望伤害
  - 禁用对手的威胁削减（被禁宠对我方的期望伤害总和，越高越好）
"""
import random
import statistics
import sys

sys.path.insert(0, r"E:\seer研究室\work")
import battle_policy as BP  # noqa: E402

TRIALS = 400
SEED = 20261130


def build_mock(pol, rng, n=12):
    """随机生成 n 只 100 级宠物：种族随机、技能取自种族属性对应的高威力技能。"""
    species_pool = [sid for sid, m in pol.monsters.items() if (m.get("type") or "").strip()]
    move_pool_by_type = {}
    for sid, mv in pol.moves.items():
        if (mv.get("power") or 0) <= 0:
            continue
        for t in (mv.get("type_name") or "").replace("、", " ").split():
            move_pool_by_type.setdefault(t, []).append(sid)
    pets = []
    for _ in range(n):
        species = rng.choice(species_pool)
        attr = pol.attr_of(species)
        types = attr.replace("、", " ").split()
        skills = []
        for t in types:
            pool = move_pool_by_type.get(t) or []
            if pool:
                skills.extend(rng.sample(pool, min(3, len(pool))))
        if not skills:
            skills = [sid for sid, mv in list(pol.moves.items())[:500]
                      if (mv.get("power") or 0) > 0][:3]
        skills = list(dict.fromkeys(skills))[:6]
        if not skills:
            continue
        pets.append({
            "id": species,
            "catchTime": rng.randint(0x40000000, 0x7FFFFFFF),
            "level": 100,
            "skills": skills,
            "skill_levels": [10] + [5] * (len(skills) - 1),
        })
    return pets


def move_damage_proxy(pol, move_id, def_attr):
    mv = pol.moves.get(int(move_id)) or {}
    power = mv.get("power") or 0
    if power <= 0:
        return 0.0
    f = pol.factor(mv.get("type_name") or "", def_attr)
    acc = (mv.get("accuracy") or 100) / 100.0
    return power * f * acc


def best_damage(pol, pet, target_attr):
    best = 0.0
    for sid in (pet.get("skills") or []):
        best = max(best, move_damage_proxy(pol, sid, target_attr))
    return best


def advantage(pol, our_team, opp_team):
    """我方期望伤害 / 对方期望伤害（越大越好）。"""
    if not our_team or not opp_team:
        return 1.0
    off = []
    for p in our_team:
        off.append(statistics.mean(best_damage(pol, p, pol.attr_of(q["id"])) for q in opp_team))
    defn = []
    for q in opp_team:
        defn.append(statistics.mean(best_damage(pol, q, pol.attr_of(p["id"])) for p in our_team))
    return (statistics.mean(off) + 1.0) / (statistics.mean(defn) + 1.0)


def banned_threat(pol, banned, our_team):
    """被禁对手宠物对我方造成的期望伤害总和（越高说明禁得越准）。"""
    total = 0.0
    for q in banned:
        total += statistics.mean(best_damage(pol, q, pol.attr_of(p["id"])) for p in our_team) \
            if our_team else 0.0
    return total


def old_pick(pol, pets, need, exclude_ct):
    ordered = sorted(pets, key=pol.pet_score, reverse=True)
    return [p for p in ordered if p["catchTime"] not in exclude_ct][:need]


def eval_mode(pol, rng, need, bans_n):
    adv_old, adv_new, ban_old, ban_new = [], [], [], []
    improved = 0
    for _ in range(TRIALS):
        our = build_mock(pol, rng)
        opp = build_mock(pol, rng)
        opp_attrs = [pol.attr_of(q["id"]) for q in opp]

        # 对手禁我方：双方策略下保持一致（对手按 pet_score 禁我方最强 bans_n 只）
        opp_bans_ct = {p["catchTime"] for p in old_pick(pol, our, bans_n, set())}

        # 旧策略：禁对手前 bans_n 只；按强度选人
        old_bans = opp[:bans_n]
        old_bans_ct = {q["catchTime"] for q in old_bans}
        picks_old = old_pick(pol, our, need, opp_bans_ct)
        # 新策略（与 flash_bot._bp 一致）：
        # 1) 先用按强度预选的阵容属性评估对手威胁 2) 按威胁禁宠 3) 按“禁后对手属性”选人
        _pre_team_ct = []
        try:
            _pre_team_ct = pol.select_team(our, opp_attrs, 6)
        except Exception:  # noqa: BLE001
            _pre_team_ct = []
        _by_ct0 = {p["catchTime"]: p for p in our}
        our_attrs = [pol.attr_of(_by_ct0[ct]["id"]) for ct in _pre_team_ct if ct in _by_ct0]
        try:
            new_bans_ct = set(pol.select_bans(opp, our_attrs, bans_n))
        except Exception:  # noqa: BLE001
            new_bans_ct = set()
        new_bans = [q for q in opp if q["catchTime"] in new_bans_ct]
        opp_attrs_after = [pol.attr_of(q["id"]) for q in opp
                           if q["catchTime"] not in new_bans_ct] or list(opp_attrs)
        try:
            new_picks_ct = pol.select_team(our, opp_attrs_after, need, exclude=opp_bans_ct)
        except Exception:  # noqa: BLE001
            new_picks_ct = []
        by_ct = {p["catchTime"]: p for p in our}
        picks_new = [by_ct[ct] for ct in new_picks_ct if ct in by_ct]
        if len(picks_new) < need:
            picks_new += [p for p in old_pick(pol, our, need, opp_bans_ct) if p not in picks_new]

        opp_team_old = [q for q in opp if q["catchTime"] not in old_bans_ct]
        opp_team_new = [q for q in opp if q["catchTime"] not in new_bans_ct]
        a_old = advantage(pol, picks_old, opp_team_old)
        a_new = advantage(pol, picks_new, opp_team_new)
        adv_old.append(a_old)
        adv_new.append(a_new)
        ban_old.append(banned_threat(pol, old_bans, picks_old))
        ban_new.append(banned_threat(pol, new_bans, picks_new))
        if a_new > a_old:
            improved += 1
    print("need=%d bans=%d  trials=%d" % (need, bans_n, TRIALS))
    print("  优势比 old=%.3f new=%.3f（+%.1f%%） 中位 old=%.3f new=%.3f"
          % (statistics.mean(adv_old), statistics.mean(adv_new),
             (statistics.mean(adv_new) / max(1e-9, statistics.mean(adv_old)) - 1) * 100,
             statistics.median(adv_old), statistics.median(adv_new)))
    print("  新策略更优的场次: %d/%d (%.0f%%)" % (improved, TRIALS, improved * 100.0 / TRIALS))
    print("  禁宠质量(被禁宠对我方威胁) old=%.1f new=%.1f（+%.1f%%）"
          % (statistics.mean(ban_old), statistics.mean(ban_new),
             (statistics.mean(ban_new) / max(1e-9, statistics.mean(ban_old)) - 1) * 100))


def main():
    rng = random.Random(SEED)
    pol = BP.get_policy()
    print("数据库: 技能 %d / 精灵 %d / 属性 %d（1_58）"
          % (len(pol.moves), len(pol.monsters), len(pol.type_names)))
    eval_mode(pol, rng, 3, 2)   # 3v3：禁 2 选 3
    eval_mode(pol, rng, 6, 3)   # 6v6：禁 3 选 6
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
