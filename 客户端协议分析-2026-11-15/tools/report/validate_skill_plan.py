"""用 1231 场真实战报验证"出招决策表"的准确率。

口径（三道，从宽到严）：
  1. **该精灵有没有配置**：这一手所用精灵在出招表里存在
  2. **在不在配置序列里**：实际用的技能 ∈ 该精灵面对当前对手的技能序列（不限顺序）
  3. **精确命中**：按 turn 取模选出的技能 == 实际技能

数据：
  E:\\seer研究室\\最新战报拉取-*\\battles.json   每场的 ours/enemy 逐手记录（含技能名）
  configuration\\converted\\精灵出招\\*.ini      决策表

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\report\\validate_skill_plan.py
"""

from __future__ import annotations

import collections
import glob
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "report"))

from petmeta import pets as pet_table, skills as skill_table  # noqa: E402
from skill_plan import SkillPlanner                             # noqa: E402

CFG_ROOT = r"E:\seer研究室"


def name_maps():
    pet_name2id = {}
    for pid, m in pet_table().items():
        if m.get("name"):
            pet_name2id.setdefault(m["name"], pid)
    skill_name2id = {}
    for sid, m in skill_table().items():
        if m.get("name"):
            skill_name2id.setdefault(m["name"], sid)
    return pet_name2id, skill_name2id


def load_battles():
    """去重后的 battles.json 记录（sha256 去重）。"""
    best = {}
    for p in glob.glob(os.path.join(CFG_ROOT, "最新战报拉取-*", "battles.json")):
        try:
            rows = json.load(open(p, encoding="utf-8"))
        except Exception:                                    # noqa: BLE001
            continue
        for b in rows:
            sh = b.get("sha256")
            if sh and sh not in best:
                best[sh] = b
    return list(best.values())


def main() -> int:
    planner = SkillPlanner()
    print("决策表:", planner.stats())
    pet2id, skill2id = name_maps()
    battles = load_battles()
    print("战报(去重): %d 场" % len(battles))

    total = has_plan = in_seq = exact = 0
    skip_unknown = 0
    per_pet = collections.Counter()
    per_pet_hit = collections.Counter()

    for b in battles:
        # 对手每回合的场上精灵（用敌方出手记录近似）
        opp_by_turn = {}
        for e in b.get("enemy") or []:
            t = e.get("turn")
            a = e.get("actor")
            if t and a and a in pet2id and t not in opp_by_turn:
                opp_by_turn[t] = pet2id[a]
        turn_of_matchup = collections.Counter()
        for o in b.get("ours") or []:
            actor, skname, turn = o.get("actor"), o.get("skill"), o.get("turn")
            if not actor or not skname or not turn:
                continue
            sid = skill2id.get(skname)
            if not sid:
                skip_unknown += 1
                continue
            total += 1
            per_pet[actor] += 1
            opp = opp_by_turn.get(turn, 0)
            if not planner.has_plan(actor):
                continue
            has_plan += 1
            seq = planner.sequence_for(actor, opp)
            if sid in seq:
                in_seq += 1
                per_pet_hit[actor] += 1
            turn_of_matchup[(actor, opp)] += 1
            pred = planner.choose(actor, opp, turn_of_matchup[(actor, opp)])
            if pred == sid:
                exact += 1

    print("\n总出手: %d（技能名无法映射而跳过 %d）" % (total, skip_unknown))
    if not total:
        return 2
    print("1) 该精灵有出招配置:      %5d / %5d = %.1f%%" % (has_plan, total, has_plan * 100.0 / total))
    print("2) 实际技能在配置序列里:  %5d / %5d = %.1f%%" % (in_seq, has_plan or 1,
                                                            in_seq * 100.0 / max(has_plan, 1)))
    print("   占全部出手:            %5d / %5d = %.1f%%" % (in_seq, total, in_seq * 100.0 / total))
    print("3) 精确命中(按轮转位置):  %5d / %5d = %.1f%%" % (exact, has_plan or 1,
                                                            exact * 100.0 / max(has_plan, 1)))

    print("\n按精灵看（出手数 / 在序列内）:")
    for name, n in per_pet.most_common(10):
        print("  %-16s %5d / %5d = %.0f%%"
              % (name, per_pet_hit[name], n, per_pet_hit[name] * 100.0 / n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
