"""模拟"对手未知"（3v3 常见）时的策略表现，并对比加一张 (我方精灵, 阶段) 表的效果。

背景：3v3 对局不发送 `41635`（对手阵容），所以运行时 opp 恒为 0，
模型会一路 fallback 到 m1（该精灵最高频技能）→ 决策几乎恒定（实测 45/48 都是同一个技能），
实机一致率 47.9%，还不如"永远出最高频那只"的 50%。

本脚本离线验证：新增 m4 = (我方精灵, 回合阶段) 表（忽略对手），
在**把 opp 强制置 0** 的测试集上，能否优于 m1。

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\report\\eval_no_opp_policy.py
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
from skill_policy import phase_of                              # noqa: E402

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

    samples = []
    for b in load_battles():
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
            if sid and pid:
                samples.append({"battle": b.get("sha256"), "turn": turn,
                                "my": pid, "opp": opp_by_turn.get(turn, 0), "skill": sid})
    print("样本 %d" % len(samples))

    by_battle = collections.defaultdict(list)
    for s in samples:
        by_battle[s["battle"]].append(s)
    keys = list(by_battle)
    random.seed(42)
    random.shuffle(keys)
    cut = int(len(keys) * 0.8)
    train = [s for k in keys[:cut] for s in by_battle[k]]
    test = [s for k in keys[cut:] for s in by_battle[k]]

    m1 = collections.defaultdict(collections.Counter)
    m4 = collections.defaultdict(collections.Counter)
    for s in train:
        m1[s["my"]][s["skill"]] += 1
        m4[(s["my"], phase_of(s["turn"]))][s["skill"]] += 1

    def pick(c):
        return c.most_common(1)[0][0] if c else 0

    # 模拟 3v3：把 opp 抹成 0
    hit1 = hit4 = hit4_top3 = 0
    for s in test:
        a = pick(m1.get(s["my"]))
        b = pick(m4.get((s["my"], phase_of(s["turn"]))) or m1.get(s["my"]))
        if a == s["skill"]:
            hit1 += 1
        if b == s["skill"]:
            hit4 += 1
        c = m4.get((s["my"], phase_of(s["turn"]))) or m1.get(s["my"])
        if c and s["skill"] in [x for x, _ in c.most_common(3)]:
            hit4_top3 += 1

    n = len(test)
    print("\n【模拟对手未知(opp=0)】测试 %d 手" % n)
    print("  只用 m1(该精灵最高频)        %.1f%%" % (hit1 * 100.0 / n))
    print("  m4(精灵,阶段) + m1 兜底      %.1f%%   top3 %.1f%%"
          % (hit4 * 100.0 / n, hit4_top3 * 100.0 / n))

    # 参考：对手已知时（6v6）
    m2 = collections.defaultdict(collections.Counter)
    m3 = collections.defaultdict(collections.Counter)
    for s in train:
        m2[(s["my"], s["opp"])][s["skill"]] += 1
        m3[(s["my"], s["opp"], phase_of(s["turn"]))][s["skill"]] += 1
    hit3 = sum(1 for s in test
               if pick(m3.get((s["my"], s["opp"], phase_of(s["turn"])))
                       or m2.get((s["my"], s["opp"])) or m1.get(s["my"])) == s["skill"])
    print("\n【对手已知(6v6)】测试 %d 手" % n)
    print("  m3/m2/m1 链                  %.1f%%" % (hit3 * 100.0 / n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
