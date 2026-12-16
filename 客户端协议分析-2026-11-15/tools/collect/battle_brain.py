"""battle_brain v2：加 PP 跟踪 + 封印技能规避（可热重载）。"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from names import get_names                      # noqa: E402
from report.script_policy import ScriptPolicy    # noqa: E402


class _Shim:
    def __init__(self, ct, skills):
        self.my_active = ct
        self._skills = skills
        self.my_pets = {}
        self.hp = {}
        self.opp_pets = {}
        self.opp_active = 0

    def my_active_pet(self):
        return {"id": 0, "skillSlots": [{"skillId": x} for x in self._skills]}


class Brain:
    def __init__(self, log=print, package: str = ""):
        self.log = log
        self.policy = None
        self.skills_of = {}
        self.petid_of = {}
        self.pp = {}              # (catchTime, skillId) -> pp
        self.locked = {}          # catchTime -> set(封印技能)
        self.cur_my = 0
        self.cur_opp = 0
        self.cursor = {}
        self.event = "loop"
        self.my_skills = []
        self._my_dead = False
        self._opp_dead = False
        self._dbg_count = 0
        self.allow_items = False   # 库存未知时不用药，避免浪费回合
        try:
            self.policy = ScriptPolicy(package) if package else ScriptPolicy()
            self.log("规则引擎：%s / %d 个脚本"
                     % (os.path.basename(getattr(self.policy, "package", "?")),
                        len(getattr(self.policy, "plans", {}))))
        except Exception as e:                       # noqa: BLE001
            self.log("规则引擎加载失败: %s" % e)

    # ---------------------------------------------------------------- 更新
    def update(self, info, my_uid):
        if not info:
            return
        nm = get_names()
        my_ct = opp_ct = 0
        my_dead = opp_dead = False
        try:
            for seg in info.get("segments") or []:
                ct = seg.get("petcatchtime", 0)
                sl = [x.get("skillId") for x in (seg.get("skillList") or [])]
                if ct and sl:
                    self.skills_of[ct] = sl
                    pid = nm.pet_by_skills_exact(sl)
                    if pid:
                        self.petid_of[ct] = pid
                # PP 记录
                for item in (seg.get("skillList") or []):
                    sid = item.get("skillId")
                    if ct and sid:
                        self.pp[(ct, sid)] = int(item.get("pp", 0))
                # 封印技能：lockedSkillArr 里 >0 且 !=1001 表示被锁
                lock = seg.get("lockedSkillArr") or []
                if ct and lock:
                    base = self.skills_of.get(ct) or []
                    locked = set()
                    for i, v in enumerate(lock):
                        if v not in (0, 1001) and i < len(base):
                            locked.add(base[i])
                    if locked:
                        self.locked[ct] = locked
                if seg.get("userID") == my_uid:
                    my_ct = ct or my_ct
                    if seg.get("remainHp") == 0:
                        my_dead = True
                elif ct:
                    opp_ct = ct
                    if seg.get("remainHp") == 0:
                        opp_dead = True
        except Exception:                            # noqa: BLE001
            return

        if my_dead:
            self._my_dead = True
        if opp_dead and not self._opp_dead:
            self.event = "kill"
        self._opp_dead = opp_dead
        if my_ct and my_ct != self.cur_my:
            if self._my_dead:
                self.event = "death_switch"
                self._my_dead = False
            else:
                self.event = "enter"
            self.cur_my = my_ct
        if opp_ct and opp_ct != self.cur_opp:
            if self.cur_opp and not opp_dead:
                self.event = "mid_switch"
            self.cur_opp = opp_ct

    # ---------------------------------------------------------------- 查询
    def my_name(self):
        pid = self.petid_of.get(self.cur_my)
        return get_names().pet(pid) if pid else ""

    def opp_pid(self):
        return self.petid_of.get(self.cur_opp, 0)

    def usable(self, sid):
        """技能是否可用（PP>0 且未被封印）。"""
        if not sid:
            return False
        if sid in (self.locked.get(self.cur_my) or set()):
            return False
        left = self.pp.get((self.cur_my, sid))
        return True if left is None else left > 0

    # ---------------------------------------------------------------- 决策
    def decide(self):
        if not self.policy or not self.cur_my:
            return None, None
        name = self.my_name()
        if not name:
            return None, None
        table = self.policy.table_of(self.event)
        seq = []
        try:
            seq = self.policy.sequence_for(name, self.opp_pid(), table)
            if not seq and table != "循环":
                seq = self.policy.sequence_for(name, self.opp_pid(), "循环")
        except Exception:                            # noqa: BLE001
            seq = []
        if not seq:
            return None, None
        key = (name, self.opp_pid(), table)
        start = self.cursor.get(key, 0)
        # 最多尝试 seq 长度次，跳过 PP 耗尽/被封印的技能
        for step in range(len(seq)):
            idx = (start + step) % len(seq)
            token = seq[idx]
            try:
                kind, val = self.policy.resolve_token(
                    token, _Shim(self.cur_my, self.skills_of.get(self.cur_my, [])))
            except Exception:                        # noqa: BLE001
                continue
            if kind == "item" and not self.allow_items:
                if self._dbg_count < 6:
                    self._dbg_count += 1
                    self.log("  [规则] 脚本要求用药，但库存未知，改用技能")
                continue
            if kind == "skill" and val and not self.usable(val):
                continue
            self.cursor[key] = idx + 1
            return kind, val
        # 全部不可用，返回 None 交给兜底
        return None, None

    def consume_event(self):
        self.event = "loop"
