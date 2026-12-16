"""从真实战报里学"出招策略"，并与配置表对比。

为什么要学：用户自己的出招配置（精灵出招\\*.ini）只覆盖了 46.5% 的实际出手
——配置是自动打用的，实战是手打的。所以要贴合实战，得从战报里学。

三种模型（从简单到复杂），都按**场次**划分训练/测试（不能用同一场同时训练和测试）：
  A. 按我方精灵取众数                    （基线）
  B. 按（我方精灵, 对手精灵）取众数
  C. B + 回合奇偶/前几手位置

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\report\\learn_skill_policy.py
"""

from __future__ import annotations

import collections
import glob
import json
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "report"))

from petmeta import pets as pet_table, skills as skill_table  # noqa: E402

CFG_ROOT = r"E:\seer研究室"


def load_battles():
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
    pet_name2id = {m["name"]: pid for pid, m in pet_table().items() if m.get("name")}
    skill_name2id = {m["name"]: sid for sid, m in skill_table().items() if m.get("name")}

    battles = load_battles()
    print("战报 %d 场" % len(battles))

    # 展开成样本
    samples = []
    for b in battles:
        opp_by_turn = {}
        for e in b.get("enemy") or []:
            t, a = e.get("turn"), e.get("actor")
            if t and a in pet_name2id and t not in opp_by_turn:
                opp_by_turn[t] = pet_name2id[a]
        for o in b.get("ours") or []:
            actor, skname, turn = o.get("actor"), o.get("skill"), o.get("turn")
            if not actor or not skname or not turn:
                continue
            sid = skill_name2id.get(skname)
            pid = pet_name2id.get(actor)
            if not sid or not pid:
                continue
            samples.append({"battle": b.get("sha256"), "turn": turn,
                            "my": pid, "opp": opp_by_turn.get(turn, 0), "skill": sid})
    print("样本(单手) %d" % len(samples))

    # 按场次切分
    by_battle = collections.defaultdict(list)
    for s in samples:
        by_battle[s["battle"]].append(s)
    keys = list(by_battle)
    random.seed(42)
    random.shuffle(keys)
    cut = int(len(keys) * 0.8)
    train = [s for k in keys[:cut] for s in by_battle[k]]
    test = [s for k in keys[cut:] for s in by_battle[k]]
    print("训练 %d / 测试 %d（按场次切分，同一场不会跨集合）" % (len(train), len(test)))

    # ---- 训练三个模型 ----
    mA = collections.defaultdict(collections.Counter)     # my -> skill
    mB = collections.defaultdict(collections.Counter)     # (my,opp) -> skill
    mC = collections.defaultdict(collections.Counter)     # (my,opp,pos) -> skill
    for s in train:
        mA[s["my"]][s["skill"]] += 1
        mB[(s["my"], s["opp"])][s["skill"]] += 1
        pos = 0 if s["turn"] <= 2 else (1 if s["turn"] <= 5 else 2)
        mC[(s["my"], s["opp"], pos)][s["skill"]] += 1
    global_top = collections.Counter(s["skill"] for s in train).most_common(1)[0][0]

    def predict(mode, s):
        if mode == "A":
            c = mA.get(s["my"])
        elif mode == "B":
            c = mB.get((s["my"], s["opp"]))
        else:
            pos = 0 if s["turn"] <= 2 else (1 if s["turn"] <= 5 else 2)
            c = mC.get((s["my"], s["opp"], pos)) or mB.get((s["my"], s["opp"]))
        if c:
            return c.most_common(1)[0][0]
        c2 = mA.get(s["my"])
        if c2:
            return c2.most_common(1)[0][0]
        return global_top

    print()
    for mode, desc in (("A", "按我方精灵取众数"), ("B", "按(我方,对手)取众数"),
                       ("C", "B + 回合阶段")):
        hit = sum(1 for s in test if predict(mode, s) == s["skill"])
        top3 = 0
        for s in test:
            c = mB.get((s["my"], s["opp"])) or mA.get(s["my"])
            if c and s["skill"] in [x for x, _ in c.most_common(3)]:
                top3 += 1
        print("  模型 %s %-18s 精确命中 %.1f%%   （top3 %.1f%%）"
              % (mode, desc, hit * 100.0 / len(test), top3 * 100.0 / len(test)))

    # 对照：配置表在同一测试集上的表现
    try:
        from skill_plan import SkillPlanner
        planner = SkillPlanner()
        covered = hit_seq = 0
        for s in test:
            name = pet_table().get(s["my"], {}).get("name", "")
            if not planner.has_plan(name):
                continue
            covered += 1
            if s["skill"] in planner.sequence_for(name, s["opp"]):
                hit_seq += 1
        if covered:
            print("  对照 配置表(在序列内)      %5.1f%%   (覆盖 %d/%d 手)"
                  % (hit_seq * 100.0 / covered, covered, len(test)))
    except Exception as e:                                   # noqa: BLE001
        print("  配置表对照失败:", e)

    # 基线：全局最常见的技能
    hit = sum(1 for s in test if s["skill"] == global_top)
    print("  基线 全局最常见技能        %.1f%%" % (hit * 100.0 / len(test)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
