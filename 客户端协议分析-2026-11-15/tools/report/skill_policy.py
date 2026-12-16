"""出招策略（可训练 + 可运行时加载）。

结论依据（tools\\report\\learn_skill_policy.py 实测，1231 场、30509 手、按场次切分）：

    基线 全局最常见技能        4.6%
    模型A 按我方精灵取众数      31.0%
    模型B 按(我方,对手)取众数   37.7%
    模型C B+回合阶段           38.6%   ← 采用
    对照 配置表(按轮转位置)     25.6%
    模型C 的 top-3 命中率       80.0%

也就是说：**从真实对局里学的比用户自己的自动配置表更贴手打**。

设计：
  * `train()` 用全部战报训练，产物写 `capture\\skill_policy.json`（可复现、可增量重训）
  * `SkillPolicy` 运行时加载产物，按 fallback 链选招：
        (我方,对手,阶段) -> (我方,对手) -> 我方精灵 -> 该精灵可选技能里威力最高的
  * 与 `battle_fsm` 的 Policy 签名兼容：`policy(state) -> Action`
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
sys.path.insert(0, _HERE)

from petmeta import pets as pet_table, skills as skill_table, type_mult  # noqa: E402

CFG_ROOT = r"E:\seer研究室"
ARTIFACT = os.path.join(_TOOLS, os.pardir, "capture", "skill_policy.json")


def _load_battles():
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


LIVE_DATASET = os.path.join(_TOOLS, os.pardir, "capture", "battle_dataset.jsonl")


def _live_samples():
    """实机采集的样本（3v3 等对局），字段：myPetId / actualSkill / round。

    这些对局里的精灵往往不在历史战报里（战报只覆盖 19 只精灵），
    所以实机样本是覆盖新精灵的唯一来源。
    """
    out = []
    if not os.path.exists(LIVE_DATASET):
        return out
    try:
        rows = [json.loads(line) for line in open(LIVE_DATASET, encoding="utf-8")]
    except Exception:                                    # noqa: BLE001
        return out
    for i, r in enumerate(rows):
        my = r.get("myPetId") or 0
        skill = r.get("actualSkill") or 0
        if not my or not skill:
            continue
        out.append({"battle": "live-%d" % i, "turn": r.get("round") or 1,
                    "my": my, "opp": 0, "skill": skill})
    return out


def _samples():
    pet_name2id = {m["name"]: pid for pid, m in pet_table().items() if m.get("name")}
    skill_name2id = {m["name"]: sid for sid, m in skill_table().items() if m.get("name")}
    out = []
    for b in _load_battles():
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
            out.append({"battle": b.get("sha256"), "turn": turn, "my": pid,
                        "opp": opp_by_turn.get(turn, 0), "skill": sid})
    live = _live_samples()
    if live:
        out += live
    return out


def phase_of(turn: int) -> int:
    if turn <= 2:
        return 0
    if turn <= 5:
        return 1
    return 2


def train(save: bool = True, seed: int = 42, holdout: float = 0.2) -> dict:
    """训练并（默认）落盘。返回 {accuracy, top3, size, artifact}"""
    samples = _samples()
    by_battle = collections.defaultdict(list)
    for s in samples:
        by_battle[s["battle"]].append(s)
    keys = list(by_battle)
    random.seed(seed)
    random.shuffle(keys)
    cut = int(len(keys) * (1 - holdout))
    train_set = [s for k in keys[:cut] for s in by_battle[k]]
    test_set = [s for k in keys[cut:] for s in by_battle[k]]

    # 训练（用训练集评估，再用全集重训落盘）
    def build(rows):
        m2 = collections.defaultdict(collections.Counter)
        m3 = collections.defaultdict(collections.Counter)
        m1 = collections.defaultdict(collections.Counter)
        m4 = collections.defaultdict(collections.Counter)   # (my, phase)：对手未知时用
        for s in rows:
            m1[s["my"]][s["skill"]] += 1
            m2[(s["my"], s["opp"])][s["skill"]] += 1
            m3[(s["my"], s["opp"], phase_of(s["turn"]))][s["skill"]] += 1
            m4[(s["my"], phase_of(s["turn"]))][s["skill"]] += 1
        return m1, m2, m3, m4

    m1, m2, m3, m4 = build(train_set)

    def predict(s):
        for c in (m3.get((s["my"], s["opp"], phase_of(s["turn"]))),
                  m2.get((s["my"], s["opp"])),
                  m4.get((s["my"], phase_of(s["turn"]))),      # 对手未知时靠它
                  m1.get(s["my"])):
            if c:
                return c.most_common(1)[0][0]
        return 0

    hit = sum(1 for s in test_set if predict(s) == s["skill"])
    top3 = 0
    for s in test_set:
        c = (m3.get((s["my"], s["opp"], phase_of(s["turn"])))
             or m2.get((s["my"], s["opp"]))
             or m4.get((s["my"], phase_of(s["turn"]))) or m1.get(s["my"]))
        if c and s["skill"] in [x for x, _ in c.most_common(3)]:
            top3 += 1

    # 用全集重训后落盘
    m1, m2, m3, m4 = build(samples)
    artifact = {
        "trained_on_battles": len(by_battle),
        "trained_on_actions": len(samples),
        "holdout_accuracy": round(hit / max(len(test_set), 1), 4),
        "holdout_top3": round(top3 / max(len(test_set), 1), 4),
        "m1": {str(k): [{"skill": s, "n": n} for s, n in c.most_common(6)]
               for k, c in m1.items()},
        "m2": {"%d,%d" % k: [{"skill": s, "n": n} for s, n in c.most_common(6)]
               for k, c in m2.items()},
        "m3": {"%d,%d,%d" % k: [{"skill": s, "n": n} for s, n in c.most_common(6)]
               for k, c in m3.items()},
        "m4": {"%d,%d" % k: [{"skill": s, "n": n} for s, n in c.most_common(6)]
               for k, c in m4.items()},
    }
    if save:
        os.makedirs(os.path.dirname(os.path.abspath(ARTIFACT)), exist_ok=True)
        with open(ARTIFACT, "w", encoding="utf-8") as fh:
            json.dump(artifact, fh, ensure_ascii=False)
    return {"accuracy": artifact["holdout_accuracy"], "top3": artifact["holdout_top3"],
            "battles": artifact["trained_on_battles"],
            "actions": artifact["trained_on_actions"], "artifact": artifact}


class SkillPolicy:
    """运行时策略：加载产物，按 fallback 链选招。"""

    def __init__(self, artifact: str = ARTIFACT, fallback_plan: bool = True):
        self.artifact_path = artifact
        data = {}
        if os.path.exists(artifact):
            try:
                data = json.load(open(artifact, encoding="utf-8"))
            except Exception:                                # noqa: BLE001
                data = {}
        self.m1 = {int(k): v for k, v in (data.get("m1") or {}).items()}
        self.m2 = {}
        for k, v in (data.get("m2") or {}).items():
            a, b = k.split(",")
            self.m2[(int(a), int(b))] = v
        self.m4 = {}
        for k, v in (data.get("m4") or {}).items():
            a, b = k.split(",")
            self.m4[(int(a), int(b))] = v
        self.m3 = {}
        for k, v in (data.get("m3") or {}).items():
            a, b, c = k.split(",")
            self.m3[(int(a), int(b), int(c))] = v
        self.meta = {k: data.get(k) for k in
                     ("trained_on_battles", "trained_on_actions",
                      "holdout_accuracy", "holdout_top3")}
        self.planner = None
        if fallback_plan:
            try:
                from skill_plan import SkillPlanner
                self.planner = SkillPlanner()
            except Exception:                                # noqa: BLE001
                self.planner = None

    # ---------------------------------------------------------------- 内部
    @staticmethod
    def _first(table, key):
        rows = table.get(key)
        return rows[0]["skill"] if rows else 0

    def _heuristic(self, state) -> int:
        """最后兜底：该精灵可选技能里"威力×克制"最高的。"""
        pet = state.my_active_pet()
        best, best_score = 0, -1.0
        opp_types = []
        opp = state.opp_pets.get(state.opp_active) if state.opp_pets else None
        if opp:
            try:
                opp_types = pet_table().get(opp["id"], {}).get("types", [])
            except Exception:                                # noqa: BLE001
                opp_types = []
        for slot in pet.get("skillSlots", []):
            sid = slot.get("skillId") or 0
            if not sid:
                continue
            meta = skill_table().get(sid, {})
            power = meta.get("power", 0)
            types = meta.get("types") or []
            mult = type_mult(types, opp_types) if (types and opp_types) else 1.0
            score = power * mult + (1 if meta.get("priority", 0) else 0)
            if score > best_score:
                best, best_score = sid, score
        return best

    def choose_skill(self, state) -> int:
        my_name = pet_table().get(state.my_active_pet().get("id", 0), {}).get("name", "")
        my_id = state.my_active_pet().get("id", 0)
        opp = state.opp_pets.get(state.opp_active) if getattr(state, "opp_pets", None) else None
        opp_id = opp.get("id", 0) if opp else 0
        turn = state.round or 1
        allowed = set(state.available_skills()) if state.available_skills() else set()

        sid = self._first(self.m3, (my_id, opp_id, phase_of(turn)))
        if not sid:
            sid = self._first(self.m2, (my_id, opp_id))
        if not sid:
            sid = self._first(self.m4, (my_id, phase_of(turn)))   # 对手未知时
        if not sid:
            sid = self._first(self.m1, my_id)
        # 安全闸：学到模型可能给出"该精灵当前没带"的技能（同种不同配招），
        # 那种包发出去会被服务端拒。必须落在当前技能槽里，否则下探。
        if sid and allowed and sid not in allowed:
            sid = 0
        if not sid and self.planner and my_name:
            v = self.planner.choose(my_name, opp_id, turn)
            if isinstance(v, int):
                sid = v if (not allowed or v in allowed) else 0
        if not sid:
            sid = self._heuristic(state)
        return sid

    # ---------------------------------------------------------------- 策略接口
    def __call__(self, state):
        """给 battle_fsm 用：返回 Action(2405, 4字节技能ID) 或 None。"""
        from seerproto import battle_fsm
        sid = self.choose_skill(state)
        if not sid:
            return None
        return battle_fsm.Action(battle_fsm.CMD_USE_SKILL,
                                 int(sid).to_bytes(4, "big"),
                                 "learned policy")


if __name__ == "__main__":
    r = train()
    print("训练完成: 场次 %d, 出手 %d" % (r["battles"], r["actions"]))
    print("留出集: 精确 %.1f%%, top3 %.1f%%"
          % (r["accuracy"] * 100, r["top3"] * 100))
    print("产物:", os.path.abspath(ARTIFACT))
    p = SkillPolicy()
    print("运行时策略加载:", p.meta)
