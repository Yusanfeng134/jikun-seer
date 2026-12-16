# -*- coding: utf-8 -*-
"""离线自博弈模拟器（简化版）：用本地数据库模拟 3v3，对比不同战术参数。

用途示例：
  python battle_sim.py            # 默认各 300 场对比：换宠开/关/阈值0.3
  python battle_sim.py 500        # 指定场次

简化假设：
  - 伤害 = 2.67 * 威力 * 属性克制 * 命中 * (攻击/防御)  （用日志伤害系数校准区间）
  - HP = 种族体力 * 6；攻击=物攻/特攻较高者; 防御=物防/特防均值
  - 对手只攻击（不主动换宠）；我方按策略出招+可选换宠规则
"""
import random
import sys

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

import battle_policy as BP  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

WORK = r"E:\seer研究室\work"
DMG_SCALE = 2.67
HP_SCALE = 6.0
MAX_TURNS = 40


class SimPet:
    def __init__(self, species, name, hp, atk, dfn, spe, skills, src=None):
        self.species = species
        self.name = name
        self.maxhp = max(1.0, hp)
        self.hp = self.maxhp
        self.atk = atk
        self.dfn = dfn
        self.spe = spe
        self.skills = skills
        self.src = src or {}

    def alive(self):
        return self.hp > 0


def make_pet(pol, species):
    mon = pol.monsters.get(species) or {}
    sk = []
    for tok in (mon.get("skills") or "").replace(",", " ").split():
        try:
            sk.append(int(tok))
        except ValueError:
            continue
    keys = [s for s in sk if (pol.moves.get(s) or {}).get("power", 0) > 0]
    if not keys:
        keys = sk[:4]
    atk = max(mon.get("atk") or 0, mon.get("spa") or 0)
    hp = max(1, int((mon.get("hp") or 150) * HP_SCALE))
    dfn = max(1, int(((mon.get("def") or 110) + (mon.get("spd") or 110)) / 2.0))
    return SimPet(species, mon.get("name") or str(species), hp, max(10, atk),
                  dfn, mon.get("spe") or 100, keys)


def our_pets(pol):
    _e, pets = parse_pet_segments(open(WORK + r"\init_919067599.bin", "rb").read())
    out = []
    for p in pets[:6]:
        mon = pol.monsters.get(p["id"]) or {}
        sk = [int(s) for s in (p.get("skills") or []) if s]
        sk = [s for s in sk[:4] if (pol.moves.get(s) or {}).get("power", 0) > 0] or sk[:4]
        out.append(SimPet(p["id"], mon.get("name") or str(p["id"]),
                          int((mon.get("hp") or 150) * HP_SCALE),
                          max(10, max(mon.get("atk") or 0, mon.get("spa") or 0)),
                          max(1, int(((mon.get("def") or 110) + (mon.get("spd") or 110)) / 2.0)),
                          mon.get("spe") or 100, sk, src=p))
    return out


def best_damage_move(pol, pet, opp):
    oa = pol.attr_of(opp.species)
    best = (0.0, None)
    for sid in pet.skills:
        mv = pol.moves.get(sid) or {}
        pw = mv.get("power") or 0
        if pw <= 0:
            continue
        f = pol.factor(mv.get("type_name") or "", oa)
        acc = float(mv.get("accuracy") or 100) / 100.0
        dmg = DMG_SCALE * pw * f * acc * (pet.atk / max(1.0, opp.dfn))
        if dmg > best[0]:
            best = (dmg, mv)
    return best


def deal(att, dfn):
    return max(0.0, att)


def pick_opp_next(pol, opp_team):
    if not opp_team:
        return None
    return max(opp_team, key=lambda p: pol.pet_score(p.src) * (1.0 if p.alive() else 0))


def sim_one(pol, our_team, opp_team, use_switch=True, switch_thr=0.20, new_rule=False):
    me = [SimPet(p.species, p.name, p.maxhp, p.atk, p.dfn, p.spe, list(p.skills)) for p in our_team]
    op = [SimPet(p.species, p.name, p.maxhp, p.atk, p.dfn, p.spe, list(p.skills)) for p in opp_team]
    turn = 0
    while turn < MAX_TURNS:
        turn += 1
        a = next((p for p in me if p.alive()), None)
        b = next((p for p in op if p.alive()), None)
        if a is None or b is None:
            break
        # 我方换宠决策（new_rule: 仅在低血且对位劣势时换）
        switched = False
        if use_switch and a.hp / a.maxhp < switch_thr:
            bench = [p for p in me if p is not a and p.alive()]
            _oa = pol.attr_of(b.species)
            _ma = pol.attr_of(a.species)
            _mkt_bad = (pol.factor(_ma, _oa) < 0.85
                        or pol.factor(_oa, _ma) >= 1.5)
            if bench and (_mkt_bad or not new_rule):
                cand = max(bench, key=lambda p: pol.factor(pol.attr_of(p.species), _oa))
                if pol.factor(pol.attr_of(cand.species), _oa) >= 1.2:
                    a = cand
                    switched = True
        # 双方行动顺序（速度）
        acts = []
        if switched:
            acts = [(a, "wait"), (b, "atk")]
        else:
            acts = [(a, "atk"), (b, "atk")]
        acts.sort(key=lambda x: x[0].spe, reverse=True)
        for pet, act in acts:
            if not pet.alive():
                continue
            if act == "atk":
                target = b if pet is a else a
                if not target.alive():
                    continue
                dmg, mv = best_damage_move(pol, pet, target)
                if dmg > 0:
                    target.hp -= dmg
                    if target.hp <= 0:
                        target.hp = 0
                        if target is a:
                            nxt = next((p for p in me if p.alive()), None)
                            if nxt:
                                a = nxt
                        else:
                            nxt = next((p for p in op if p.alive()), None)
                            if nxt:
                                b = nxt
        if not any(p.alive() for p in me):
            return False
        if not any(p.alive() for p in op):
            return True
    return None  # 平局


def run_variant(pol, our_team, n, use_switch, thr, new_rule=False):
    species_pool = [sp for sp, mon in pol.monsters.items()
                    if (mon.get("hp") or 0) >= 150 and (mon.get("skills") or "").strip()]
    wins = loss = draws = 0
    for _ in range(n):
        opp = [make_pet(pol, random.choice(species_pool)) for _ in range(3)]
        r = sim_one(pol, our_team, opp, use_switch=use_switch, switch_thr=thr, new_rule=new_rule)
        if r is True:
            wins += 1
        elif r is False:
            loss += 1
        else:
            draws += 1
    return wins, loss, draws


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    random.seed(20261205)
    pol = BP.get_policy()
    our = our_pets(pol)
    print("我方阵容:", [p.name for p in our])
    for label, use_switch, thr, new_rule in (("不换宠", False, 0.0, False),
                                             ("旧规则20%", True, 0.20, False),
                                             ("新规则12%+劣势", True, 0.12, True)):
        w, l, d = run_variant(pol, our, n, use_switch, thr, new_rule=new_rule)
        print("%-12s 胜=%d 负=%d 平=%d 胜率=%.1f%%"
              % (label, w, l, d, 100.0 * w / max(1, w + l)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
