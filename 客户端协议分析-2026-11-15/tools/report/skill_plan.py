"""决策表：解析用户自己那套出招/换人配置（重聚格式），并提供选招接口。

数据源（都在 战报拉取 目录的 configuration\\converted 下）：
  BP.ini              BP 的禁选/首发/出战（已由 bp_advisor 使用）
  切换.ini            [死亡切换] <我方精灵ID>=<换人优先级列表>
  精灵出招\\<精灵名>.ini
                      [循环]
                      技能=<默认技能轮转>
                      <敌方精灵ID>=<针对该对手的技能序列>   （可含 "切走" 关键字）

用法：
    from skill_plan import SkillPlanner
    p = SkillPlanner()
    p.choose(pet_name="光之惩戒·英卡洛斯", opp_pet_id=2667, turn=1)   # -> 技能ID 或 "切走"
"""

from __future__ import annotations

import glob
import os
import re

CFG_ROOT = r"E:\seer研究室"
DEFAULT_PULL = "最新战报拉取-2026-11-15-223323-756084"
SWITCH_KEYWORD = "切走"


def _converted_dir(pull: str | None = None) -> str:
    base = os.path.join(CFG_ROOT, pull or DEFAULT_PULL, "configuration", "converted")
    if os.path.isdir(base):
        return base
    # 兜底：取最新的一个拉取目录
    cands = sorted(glob.glob(os.path.join(CFG_ROOT, "最新战报拉取-*",
                                          "configuration", "converted")))
    return cands[-1] if cands else ""


def _parse_ini(path: str) -> list:
    """返回 [(段名, {k: v})]，保持顺序。GBK。"""
    out = []
    cur = None
    try:
        text = open(path, "rb").read().decode("gbk", "ignore")
    except OSError:
        return out
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("[") and s.endswith("]"):
            cur = {}
            out.append((s[1:-1], cur))
            continue
        if cur is None or "=" not in s:
            continue
        k, _, v = s.partition("=")
        cur[k.strip()] = v.strip()
    return out


def _tokens(value: str) -> list:
    """'31847 26032' -> [31847, 26032]；'切走 26032' -> ['切走', 26032]"""
    out = []
    for tok in value.split():
        if tok.isdigit():
            out.append(int(tok))
        else:
            out.append(tok)
    return out


class SkillPlanner:
    def __init__(self, pull: str | None = None):
        self.dir = _converted_dir(pull)
        self.plans = {}      # petName -> {"rotation": [...], "vs": {oppId: [...]}}
        self.switch = {}     # section -> {myPetId: [ids]}
        self._load()

    def _load(self):
        if not self.dir:
            return
        # 出招
        for f in glob.glob(os.path.join(self.dir, "精灵出招", "*.ini")):
            name = os.path.splitext(os.path.basename(f))[0]
            plan = {"rotation": [], "vs": {}}
            for section, kv in _parse_ini(f):
                if section == "循环":
                    if "技能" in kv:
                        plan["rotation"] = [x for x in _tokens(kv["技能"]) if isinstance(x, int)]
                    for k, v in kv.items():
                        if k != "技能" and k.isdigit():
                            plan["vs"][int(k)] = _tokens(v)
                else:
                    for k, v in kv.items():
                        if k.isdigit():
                            plan["vs"][int(k)] = _tokens(v)
            self.plans[name] = plan
        # 换人
        sw = os.path.join(self.dir, "切换.ini")
        for section, kv in _parse_ini(sw):
            d = self.switch.setdefault(section, {})
            for k, v in kv.items():
                if k.isdigit():
                    d[int(k)] = [x for x in _tokens(v) if isinstance(x, int)]

    # ---------------------------------------------------------------- 查询
    def has_plan(self, pet_name: str) -> bool:
        return pet_name in self.plans

    def sequence_for(self, pet_name: str, opp_pet_id: int) -> list:
        """该精灵面对某对手时的技能序列（没有定制就用默认循环）。"""
        plan = self.plans.get(pet_name)
        if not plan:
            return []
        if opp_pet_id in plan["vs"]:
            return plan["vs"][opp_pet_id]
        return plan["rotation"]

    def choose(self, pet_name: str, opp_pet_id: int, turn: int = 1):
        """按序列选招（turn 从 1 开始，循环取模）。返回技能ID 或 '切走' / None。"""
        seq = self.sequence_for(pet_name, opp_pet_id)
        if not seq:
            return None
        idx = (max(turn, 1) - 1) % len(seq)
        return seq[idx]

    def switch_order(self, section: str, my_pet_id: int) -> list:
        return self.switch.get(section, {}).get(my_pet_id, [])

    def stats(self) -> dict:
        return {
            "dir": self.dir,
            "pets_with_plan": len(self.plans),
            "vs_rules": sum(len(p["vs"]) for p in self.plans.values()),
            "rotation_pets": sum(1 for p in self.plans.values() if p["rotation"]),
            "switch_sections": {k: len(v) for k, v in self.switch.items()},
        }


if __name__ == "__main__":
    p = SkillPlanner()
    print(p.stats())
    for name in list(p.plans)[:3]:
        plan = p.plans[name]
        print("\n%s: 默认循环=%s  定制对手数=%d"
              % (name, plan["rotation"], len(plan["vs"])))
        for opp, seq in list(plan["vs"].items())[:2]:
            print("   对 %d -> %s" % (opp, seq))
    print("\n切换段:", {k: len(v) for k, v in p.switch.items()})
