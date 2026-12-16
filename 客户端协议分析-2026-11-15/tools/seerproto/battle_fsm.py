"""战斗回合状态机（L2 自动出招的控制核心）。

只做一件事：**把"读到的帧"变成"该发什么包"**，不掺策略。
策略通过 `policy` 注入，方便以后换成出招表/BP 决策。

协议时序（2026-11-17 实测，live-2131 逐包去重后得出）：

    S 2503 NOTE_READY_TO_FIGHT        服务端喊"准备"
    C 2404 READY_TO_FIGHT   (正文 0B)  客户端确认      ← 状态机发出
    S 2404 READY_TO_FIGHT   (4B)
    S 2504 NOTE_START_FIGHT            战斗开始
    S 2595 NOTE_BATTLE_BUFF (小)       初始状态（stageId=OnStage/BeforeFirst）
    S 47341 (可变长)                   **出招请求（推断）**
    C 2405 USE_SKILL        (技能ID 4B) ← 状态机发出
    S 2405 USE_SKILL                   回执
    S 2595 (大)                        阶段快照（含双方护盾/异常/能力等级/buff）
    S 2505 NOTE_USE_SKILL              回合结算（AttackValue：伤害/剩余HP）
    ...（下一回合再来 47341）...
    S 2506 FIGHT_OVER                  结束

换人/道具：C 2407 (catchTime 4B) / C 2406 (12B)，同样在"可行动"时发。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from seerproto import bags, battle, commands  # noqa: E402

# 关键命令号（都已在实抓里验证）
CMD_READY_NOTIFY = 2503       # S: 准备战斗通知
CMD_READY = 2404              # C/S: 确认/回执
CMD_START_FIGHT = 2504        # S: 战斗开始
CMD_USE_SKILL = 2405          # C: 选技能(4B) / S: 回执
CMD_CHANGE_PET = 2407         # C: 换人(4B) / S: ChangePetInfo
CMD_USE_PET_ITEM = 2406       # C: 用道具(12B) / S: UsePetItemInfo
CMD_NOTE_USE_SKILL = 2505     # S: 回合结算
CMD_NOTE_BATTLE_BUFF = 2595   # S: 阶段 buff 快照
CMD_FIGHT_OVER = 2506         # S: 战斗结束
CMD_TURN_REQUEST = 47341      # S: 出招请求（推断，实测紧邻每次 C 2405）
CMD_BAG = 43706               # S: 我方背包全量（提供精灵与技能槽）
CMD_OTHER_PETS = 41635        # S: 对手阵容（提供对手精灵）


@dataclass
class Action:
    """状态机要发出的动作。"""
    cmd: int
    body: bytes
    reason: str

    def __repr__(self):
        return "Action(%d, %s, %s)" % (self.cmd, self.body.hex(), self.reason)


@dataclass
class BattleState:
    phase: str = "idle"           # idle/ready/starting/fighting/finished
    my_uid: int = 0
    round: int = 0
    my_active: int = 0            # 我方场上 catchTime
    opp_active: int = 0           # 对方场上 catchTime
    my_pets: dict = field(default_factory=dict)     # catchTime -> PetInfo(dict)
    opp_pets: dict = field(default_factory=dict)    # catchTime -> OtherPeoplePetInfo
    must_switch: bool = False                       # 2505 提示我方必须换人
    pending_switch_from: int = 0                    # 哪只必须被换下（换人成功后清 0）
    pp_left: dict = field(default_factory=dict)     # (catchTime, skillId) -> 剩余PP
    irregular_round: int = -1                      # 出现换人/道具的回合（该回合不改写技能）
    event: str = "loop"                              # 当前事件（决定用哪张脚本表）
    pending_switch_to: int = 0                     # 客户端请求换到的 catchTime（未经服务端确认）
    active_confirmed_round: int = -1               # 本回合是否已由 2595 确认过 my_active
    hp: dict = field(default_factory=dict)          # catchTime -> 剩余HP
    my_buffs: list = field(default_factory=list)    # [(id, name, ...)]
    opp_buffs: list = field(default_factory=list)
    ability_lv: dict = field(default_factory=dict)  # 我方能力等级
    shield: int = 0
    alive_self: int = 0
    alive_opp: int = 0
    turn_requested: bool = False   # 收到 47341、还没出招
    last_skill: int = 0
    result: Optional[dict] = None

    def my_active_pet(self) -> dict:
        return self.my_pets.get(self.my_active, {})

    def available_skills(self) -> list:
        """我方场上精灵当前可选的技能 id 列表（来自 43706 的 skillSlots）。"""
        pet = self.my_active_pet()
        return [s.get("skillId", 0) for s in pet.get("skillSlots", []) if s.get("skillId")]

    def alive_pets(self) -> list:
        """还没死的我方 catchTime 列表（HP>0 或未知）。"""
        out = []
        for ct in self.my_pets:
            hp = self.hp.get(ct)
            if hp is None or hp > 0:
                out.append(ct)
        return out


# 默认策略：有技能就发第一个（占位，真正的出招表以后注入）
def policy_first_skill(state: BattleState) -> Optional[Action]:
    skills = state.available_skills()
    if not skills:
        return None
    return Action(CMD_USE_SKILL, int(skills[0]).to_bytes(4, "big"), "默认策略:第一个技能")


Policy = Callable[[BattleState], Optional[Action]]


class BattleFSM:
    def __init__(self, my_uid: int = 0, policy: Policy = policy_first_skill):
        self.state = BattleState(my_uid=my_uid)
        self.policy = policy
        self.log = []
        # 本回合决策：收到 47341 时写入，改写层据此替换客户端要发的 2405
        self.pending_action: Optional[Action] = None

    # ---------------------------------------------------------------- 入口
    def on_frame(self, direction: str, cmd: int, body: bytes) -> list:
        """喂一帧，返回本帧应该发出去的动作（通常 0 或 1 个）。"""
        if direction == "C":
            self._on_c2s(cmd, body)
            return []
        return self._on_s2c(cmd, body)

    # ---------------------------------------------------------------- C2S
    def _on_c2s(self, cmd: int, body: bytes):
        st = self.state
        if cmd == CMD_READY:
            self._note("我方已确认准备")
        elif cmd == CMD_USE_SKILL and len(body) >= 4:
            st.last_skill = int.from_bytes(body[:4], "big")
            _k = (st.my_active, st.last_skill)
            if _k in st.pp_left and st.pp_left[_k] > 0:
                st.pp_left[_k] -= 1            # 服务器视角的 PP 消耗
            st.turn_requested = False
            self.pending_action = None            # 已出招，决策消费完毕
            self._commit_once("出招")
            self._note("我方出招: 技能 %d" % st.last_skill)
        elif cmd == CMD_CHANGE_PET and len(body) == 4:
            st.irregular_round = st.round          # 换人回合不改写
            # 注意：这里**不**改 my_active。客户端只是"请求"换人，服务器可能拒绝；
            # 以客户端请求为准会导致我们给错误的精灵发技能 -> 服务端判非法 -> 断开。
            st.pending_switch_to = int.from_bytes(body, "big")
            st.must_switch = False                  # 已经换过，清掉"必须换人"
            st.pending_switch_from = 0
            self._commit_once("换人")
            self._note("我方请求换人 -> catchTime=%d（等服务端确认）" % st.pending_switch_to)
        elif cmd == CMD_USE_PET_ITEM:
            st.irregular_round = st.round          # 用道具回合不改写
            self._note("我方用道具")

    # ---------------------------------------------------------------- S2C
    def _on_s2c(self, cmd: int, body: bytes) -> list:
        st = self.state
        if cmd == CMD_READY_NOTIFY:
            st.phase = "ready"
            self._note("服务端: 准备战斗")
            if st.my_uid:                       # 客户端确认（正文 0 字节）
                return [Action(CMD_READY, b"", "回应准备战斗")]
            return []

        if cmd == CMD_BAG:
            self._on_bag(body)
            return []

        if cmd == CMD_OTHER_PETS:
            self._on_other_pets(body)
            return []

        if cmd == CMD_START_FIGHT:
            st.phase = "fighting"
            self._note("战斗开始")
            return []

        if cmd == CMD_NOTE_BATTLE_BUFF:
            self._on_buff(body)
            return []

        if cmd == CMD_TURN_REQUEST:
            st.turn_requested = True
            if not st.my_pets:
                self.pending_action = None
                self._note("收到出招请求，但还没有我方精灵数据"
                           "（工具启动后请先打开一次背包，否则无法选技能）")
                return []
            act = self.policy(st)
            if act is None:
                self.pending_action = None
                self._note("收到出招请求，但策略没有动作")
                return []
            self.pending_action = act          # 交给改写层使用
            self._note("收到出招请求 -> 决策 %d" % act.cmd)
            return [act]

        if cmd == CMD_NOTE_USE_SKILL:
            self._on_settle(body)
            return []

        if cmd == CMD_CHANGE_PET and len(body) == 20:
            try:
                info = battle.decode_change_pet_info(body)
                if info.get("userID") == st.my_uid:
                    st.my_active = info.get("catchTime") or st.my_active
                else:
                    st.opp_active = info.get("catchTime") or st.opp_active
            except Exception:                    # noqa: BLE001
                pass
            return []

        if cmd == CMD_FIGHT_OVER:
            st.phase = "finished"
            try:
                info = battle.decode_fight_over(body)
                won = battle.fight_over_winner(info, st.my_uid)
                st.result = {"reason": info.get("reason"), "winnerID": info.get("winnerID"),
                             "roundNum": info.get("roundNum"), "won": won}
            except Exception:                    # noqa: BLE001
                st.result = None
            self._note("战斗结束: %s" % (st.result,))
            return []

        return []

    # ---------------------------------------------------------------- 解析
    def _commit_once(self, why: str = ""):
        """真正出招/换人后推进规则表游标；同一回合只推进一次。

        为什么要"每回合一次"：回合内会收到多次 2595/2505，
        若每次刷新都推进，表里的序列会被快进 2~3 倍（实测会频繁误判为"该切走"）。
        """
        st = self.state
        fn = getattr(self.policy, "commit", None)
        if fn is None:
            return
        if getattr(st, "_committed_round", None) == st.round and why != "换人":
            return
        try:
            fn(st)
        except Exception:                                # noqa: BLE001
            return
        try:
            st._committed_round = st.round
            st.event = "loop"          # 事件已被这一手消费
        except Exception:                                # noqa: BLE001
            pass

    def _refresh_decision(self, why: str = ""):
        """状态变化后刷新本回合决策。

        为什么要这么做：实战里 `47341`（出招请求）**不是每回合都发**
        （3v3 实测 23 回合只有 13 次），只靠它触发会导致一多半回合没有决策。
        所以每次收到 `2595`/`2505` 都重算一次——客户端何时发 `2405` 都已有决策可用。
        """
        st = self.state
        # 不要求 phase：工具可能在战斗中途启动，看不到 2504 战斗开始包。
        # 只要有我方精灵数据且知道场上是谁，就说明这一回合可以决策。
        if not st.my_pets or not st.my_active:
            return
        try:
            act = self.policy(st)
        except Exception:                            # noqa: BLE001
            act = None
        if act is not None:
            self.pending_action = act
            if why:
                val = int.from_bytes(act.body[:4], "big") if act.body else 0
                extra = ""
                if act.reason:
                    extra = " [%s]" % act.reason
                if act.cmd == CMD_CHANGE_PET:
                    self._note("刷新决策(%s)%s -> 换人 catchTime=%d%s"
                               % (why, extra, val, "" if not st.event else " (事件=%s)" % st.event))
                elif act.cmd == CMD_USE_PET_ITEM:
                    item = int.from_bytes(act.body[4:8], "big") if len(act.body) >= 8 else 0
                    self._note("刷新决策(%s)%s -> 用道具 %d (事件=%s)"
                               % (why, extra, item, st.event))
                else:
                    self._note("刷新决策(%s)%s -> 技能 %d (事件=%s)"
                               % (why, extra, val, st.event))

    def _on_buff(self, body: bytes):
        st = self.state
        try:
            d = battle.summarize_stage_info(body)
        except Exception:                        # noqa: BLE001
            return
        if d.get("turn"):
            st.round = d["turn"]
            if st.phase != "fighting":          # 收到回合快照 = 确定在战斗中
                st.phase = "fighting"
        for stage in d.get("stages", []):
            for side in ("p1", "p2"):
                p = stage[side]
                if not p:
                    continue
                if p["playerId"] == st.my_uid:
                    if p["catchTime"] and p["catchTime"] != st.my_active:
                        # 我方换人：如果上一只已阵亡 -> 死切登场，否则普通登场
                        prev_hp = st.hp.get(st.my_active) if st.my_active else None
                        st.event = ("death_switch" if (prev_hp == 0 or st.must_switch)
                                    else "enter")
                        self._note("事件: %s（我方换人）" % st.event)
                    if p["catchTime"]:
                        st.my_active = p["catchTime"]
                    st.shield = p["shield"]
                    st.ability_lv = p["abilityLv"]
                    st.my_buffs = p["buffs"]
                else:
                    if p["catchTime"] and p["catchTime"] != st.opp_active:
                        if st.opp_active:          # 对手换人
                            st.event = "mid_switch"
                            self._note("事件: mid_switch（对手换人）")
                    if p["catchTime"]:
                        st.opp_active = p["catchTime"]
                    st.opp_buffs = p["buffs"]

        # 我方场上精灵变了（换人成功）-> 清"必须换人"
        if st.pending_switch_from and st.my_active != st.pending_switch_from:
            st.must_switch = False
            st.pending_switch_from = 0

        if st.my_active:
            st.active_confirmed_round = st.round   # 服务端已确认本回合场上精灵
        self._refresh_decision("2595")

    def _on_settle(self, body: bytes):
        st = self.state
        try:
            d = battle.decode_use_skill_info(body)
        except Exception:                        # noqa: BLE001
            return
        if d.get("round"):
            st.round = d["round"]
        for seg in d.get("segments", []):
            ct = seg.get("petcatchtime") or 0          # 注意字段名是 petcatchtime
            hp = seg.get("remainHp")
            if ct and isinstance(hp, int) and (hp > 0 or (hp == 0 and (seg.get("maxHp") or 0) > 0)):
                st.hp[ct] = hp
                if hp == 0 and ct == st.opp_active:
                    st.event = "kill"
                    self._note("事件: kill（对手场上阵亡）")
            need = seg.get("requireSwitchCatchTime")
            if need and seg.get("userID") == st.my_uid:
                st.must_switch = True
                st.pending_switch_from = st.my_active   # 记住是哪只必须被换下
                self._note("我方需要换人（catchTime=%s）" % need)
        st.alive_self = sum(1 for ct in st.my_pets if st.hp.get(ct, 1) > 0)
        self._note("回合 %s 结算" % st.round)

    def _on_bag(self, body: bytes):
        """43706：我方背包全量 -> 记住精灵与技能槽（选技能要靠它）。"""
        try:
            info = bags.decode_backpack_response(body)
        except Exception:                        # noqa: BLE001
            return
        n = 0
        for g in info.get("groups", []):
            for p in g.get("pets", []):
                self.state.my_pets[p["catchTime"]] = p
                for sl in (p.get("skillSlots") or []):
                    pp = sl.get("pp")
                    sid = sl.get("skillId")
                    if sid and isinstance(pp, int) and pp > 0:
                        self.state.pp_left[(p["catchTime"], sid)] = pp
                n += 1
        if n:
            self._note("收到我方精灵 %d 只" % n)

    def _on_other_pets(self, body: bytes):
        """41635：对手阵容 -> 记住对手精灵（BP/换人判断要用）。"""
        try:
            info = bags.decode_other_pet_response(body)
        except Exception:                        # noqa: BLE001
            return
        for p in info.get("pets", []):
            self.state.opp_pets[p["catchTime"]] = p
        if info.get("pets"):
            self._note("收到对手精灵 %d 只" % len(info["pets"]))

        self._refresh_decision("2505")

    def _note(self, msg: str):
        self.log.append((self.state.phase, self.state.round, msg))


# ---------------------------------------------------------------- 离线回放验证
def replay(events, my_uid: int = 0, policy: Policy = policy_first_skill):
    """events: [(direction, cmd, body)]  -> (fsm, 发出的动作列表[(下标, Action)])"""
    fsm = BattleFSM(my_uid=my_uid, policy=policy)
    emitted = []
    for i, (d, cmd, body) in enumerate(events):
        for act in fsm.on_frame(d, cmd, body):
            emitted.append((i, act))
    return fsm, emitted


if __name__ == "__main__":
    print("命令号常量:", {k: v for k, v in globals().items()
                          if k.startswith("CMD_") and isinstance(v, int)})
    print("命令名:", {k: commands.name_of(v) for k, v in globals().items()
                      if k.startswith("CMD_") and isinstance(v, int)})
