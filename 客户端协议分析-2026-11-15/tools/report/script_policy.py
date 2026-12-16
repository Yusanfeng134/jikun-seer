"""规则引擎 v2：完整移植重聚的脚本语义（5 张表 + 事件驱动 + 指令归一化）。

与 v1 的差异（都来自重聚原生代码分析的实测结论）：

1. **每只精灵 5 张表**，按事件分别使用（v1 只用了 [循环]，其余被误合并）：
     [循环]      常规轮换
     [登场]      我方这只刚上场
     [击杀]      我方击杀对手后
     [中切登场]  对手中途换人上场
     [死切登场]  我方阵亡后换上这只
2. **指令归一化**：
     技能ID          -> 直接使用
     1..5            -> 当前精灵技能数组第 N 项（5 = 第五技能）
     >=1000000 系列  -> 选当前技能列表里**首个 ID>100000** 的技能（重聚的"技能石"语义）
     切走            -> 换人（按 切换.ini 优先级）
     特判切走        -> 换人（特殊分支，日志标注）
     hp / pp         -> 使用道具（2406），回血/回 PP
3. **游标按表隔离**：key = (表名, 我方实例, 对手实例)；事件变化时重置。
4. 决策与提交分离（peek/commit），避免"刷新一次就推进一格"。

事件由状态机提供：state.event ∈ {loop, enter, kill, mid_switch, death_switch}
"""

from __future__ import annotations
import paths  # noqa: E402

import glob
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, _HERE)

from petmeta import pets as pet_table  # noqa: E402

PEAK_ROOT = paths.PEAK_ROOT
SWITCH_AWAY = "切走"
SWITCH_SPECIAL = "特判切走"
SLOT_TOKENS = {1, 2, 3, 4, 5}
STONE_TOKEN = 1000001          # 技能石：选首个 ID>100000 的技能
STONE_THRESHOLD = 100000

TABLES = ("循环", "登场", "击杀", "中切登场", "死切登场")
EVENT_TO_TABLE = {
    "loop": "循环",
    "enter": "登场",
    "kill": "击杀",
    "mid_switch": "中切登场",
    "death_switch": "死切登场",
}

# hp / pp 指令对应的道具（来自重聚原生分析中出现的道具 ID）
ITEM_FOR_TOKEN = {"hp": 300157, "pp": 300017}


def _read_gbk(path: str) -> str:
    try:
        return open(path, "rb").read().decode("gbk", "ignore")
    except OSError:
        return ""


def _parse_ini(path: str):
    """-> [(段名, {k: v})]；保留段顺序与重复键。"""
    out = []
    cur = None
    for line in _read_gbk(path).splitlines():
        s = line.strip()
        if not s or s.startswith(";"):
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
    out = []
    for tok in value.split():
        if tok.isdigit():
            out.append(int(tok))
        else:
            out.append(tok)
    return out


def list_packages(root: str = PEAK_ROOT) -> list:
    out = []
    for d in sorted(glob.glob(os.path.join(root, "*"))):
        if os.path.isdir(os.path.join(d, "精灵出招")):
            out.append(d)
        elif d.lower().endswith(".sfe"):
            out.append(d)        # 加密脚本包
    return out


def _my_pet_names() -> list:
    import json
    cache = os.path.join(_TOOLS, os.pardir, "capture", "my_pets_cache.json")
    if not os.path.exists(cache):
        return []
    try:
        data = json.load(open(cache, encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        return []
    id2name = {pid: m["name"] for pid, m in pet_table().items() if m.get("name")}
    return [id2name[v["id"]] for v in data.values() if v.get("id") in id2name]


def default_package(root: str = PEAK_ROOT) -> str:
    """默认方案：按我方精灵覆盖率挑（覆盖最多者优先，同分比表数量）。"""
    pkgs = list_packages(root)
    if not pkgs:
        return ""
    mine = set(_my_pet_names())
    best, best_key = "", (-1, -1)
    for d in pkgs:
        names = {os.path.splitext(os.path.basename(f))[0]
                 for f in glob.glob(os.path.join(d, "精灵出招", "*.ini"))}
        cover = len(mine & names) if mine else 0
        key = (cover, len(names))
        if key > best_key:
            best, best_key = d, key
    return best


class ScriptPolicy:
    def __init__(self, package: str = "", root: str = PEAK_ROOT):
        pkg = package or default_package(root)
        try:
            import script_crypt
            pkg = script_crypt.load_package(pkg)
        except Exception:                            # noqa: BLE001
            pass
        self.package = pkg
        # plans[精灵名][表名] = {"default": [...], "vs": {对手ID: [...]}}
        self.plans = {}
        self.switch = {}
        self.switch_default = []
        self._cursor = {}          # (表名, 我方, 对手) -> 已出手次数
        self._last_pair = None
        self.skipped = []          # (精灵名, 技能ID)：不在技能槽里被跳过
        self.pp_skipped = []       # (精灵名, 技能ID)：PP 耗尽被跳过
        self.stones = []           # (精灵名, 选择的技能石技能ID)
        self._load()

        self.name2id = {}
        self.id2name = {}
        for pid, m in pet_table().items():
            nm = m.get("name")
            if nm:
                self.name2id.setdefault(nm, pid)
                self.id2name.setdefault(pid, nm)

    # ---------------------------------------------------------------- 载入
    def _load(self):
        if not self.package:
            return
        for f in glob.glob(os.path.join(self.package, "精灵出招", "*.ini")):
            name = os.path.splitext(os.path.basename(f))[0]
            tables = {t: {"default": [], "vs": {}} for t in TABLES}
            for section, kv in _parse_ini(f):
                sec = section.strip()
                # 兼容个别方案用 [循环]/[技能] 之类的别名
                if sec not in tables:
                    if sec in ("技能", "出招"):
                        sec = "循环"
                    else:
                        continue
                for k, v in kv.items():
                    if k in ("技能", "默认"):
                        tables[sec]["default"] = _tokens(v)
                    elif k.isdigit():
                        tables[sec]["vs"][int(k)] = _tokens(v)
            if any(tables[t]["default"] or tables[t]["vs"] for t in TABLES):
                self.plans[name] = tables

        sw = os.path.join(self.package, "切换.ini")
        if os.path.exists(sw):
            for _section, kv in _parse_ini(sw):
                for k, v in kv.items():
                    ids = [x for x in _tokens(v) if isinstance(x, int)]
                    if k == "默认":
                        self.switch_default = ids
                    elif k.isdigit():
                        self.switch[int(k)] = ids

    # ---------------------------------------------------------------- 查询
    def has_plan(self, pet_name: str) -> bool:
        return pet_name in self.plans

    def table_of(self, event: str) -> str:
        return EVENT_TO_TABLE.get(event or "loop", "循环")

    def sequence_for(self, pet_name: str, opp_id: int, table: str = "循环") -> list:
        """取某张表下的序列；缺该表则回退到 [循环]。"""
        plan = self.plans.get(pet_name)
        if not plan:
            return []
        t = plan.get(table) or {}
        if opp_id in (t.get("vs") or {}):
            return t["vs"][opp_id]
        if t.get("default"):
            return t["default"]
        if table != "循环":
            loop = plan.get("循环") or {}
            if opp_id in (loop.get("vs") or {}):
                return loop["vs"][opp_id]
            return loop.get("default") or []
        return []

    # ---------------------------------------------------------------- 指令归一化
    def resolve_token(self, token, state):
        """-> ("skill", id) / ("switch", None) / ("item", (instId, itemId)) / (None, None)"""
        my_pet = state.my_active_pet()
        slots = [s.get("skillId", 0) for s in my_pet.get("skillSlots", [])]

        if isinstance(token, str):
            if token in (SWITCH_AWAY, SWITCH_SPECIAL):
                return ("switch", None)
            if token in ITEM_FOR_TOKEN:
                return ("item", (state.my_active, ITEM_FOR_TOKEN[token]))
            return (None, None)

        if token in SLOT_TOKENS and len(slots) >= token:
            return ("skill", slots[token - 1])

        if token >= STONE_THRESHOLD:              # 技能石：首个 ID>100000 的技能
            for sid in slots:
                if sid > STONE_THRESHOLD:
                    return ("skill", sid)
            return (None, None)

        return ("skill", token)

    # ---------------------------------------------------------------- 换人目标
    def switch_target(self, state):
        my_id = state.my_active_pet().get("id", 0)
        order = self.switch.get(my_id) or self.switch_default
        alive = [ct for ct in state.my_pets
                 if ct != state.my_active
                 and (state.hp.get(ct) is None or state.hp.get(ct, 1) > 0)]
        by_id = {state.my_pets[ct]["id"]: ct for ct in alive if "id" in state.my_pets.get(ct, {})}
        for pid in order:
            if pid in by_id:
                return by_id[pid]
        return alive[0] if alive else None

    # ---------------------------------------------------------------- 决策
    def _plan(self, state):
        """算本回合动作，不推进游标 -> (action|None, cursor_key|None, next_idx|None)。"""
        from seerproto import battle_fsm

        st = state
        my_pet = st.my_active_pet()
        my_name = self.id2name.get(my_pet.get("id", 0), "")
        opp = st.opp_pets.get(st.opp_active) if getattr(st, "opp_pets", None) else None
        opp_id = (opp or {}).get("id", 0)

        # 死亡/强制换人优先（只信服务端 must_switch）
        if getattr(st, "must_switch", False):
            target = self.switch_target(st)
            if target:
                return (battle_fsm.Action(battle_fsm.CMD_CHANGE_PET,
                                          int(target).to_bytes(4, "big"),
                                          "规则:死亡切换"), None, None)

        event = getattr(st, "event", "loop") or "loop"
        table = self.table_of(event)

        seq = self.sequence_for(my_name, opp_id, table)
        if not seq:
            return (None, None, None)

        pair = (table, st.my_active, st.opp_active)
        if pair != self._last_pair:
            self._cursor[pair] = 0
            self._last_pair = pair
        idx = self._cursor.get(pair, 0)

        slots = {s.get("skillId", 0) for s in my_pet.get("skillSlots", [])}
        ppl = getattr(st, "pp_left", None)

        for step in range(len(seq)):
            token = seq[(idx + step) % len(seq)]
            kind, val = self.resolve_token(token, st)

            if kind == "switch":
                target = self.switch_target(st)
                if target:
                    return (battle_fsm.Action(battle_fsm.CMD_CHANGE_PET,
                                              int(target).to_bytes(4, "big"),
                                              "规则:%s切走(表=%s)" % (
                                                  "特判" if token == SWITCH_SPECIAL else "", table)),
                            pair, idx + step + 1)
                continue

            if kind == "item":
                inst, item = val
                # C2S 2406 正文固定 12 字节：实例ID + 道具ID + 固定0
                body = (int(inst).to_bytes(4, "big")
                        + int(item).to_bytes(4, "big")
                        + (0).to_bytes(4, "big"))
                return (battle_fsm.Action(battle_fsm.CMD_USE_PET_ITEM, body,
                                          "规则:用道具(%s, 表=%s)" % (item, table)),
                        pair, idx + step + 1)

            if kind == "skill" and val:
                if slots and val not in slots:
                    self.skipped.append((my_name, val))
                    continue
                if ppl and ppl.get((st.my_active, val), 1) <= 0:
                    self.pp_skipped.append((my_name, val))
                    continue
                if val > STONE_THRESHOLD:
                    self.stones.append((my_name, val))
                return (battle_fsm.Action(battle_fsm.CMD_USE_SKILL,
                                          int(val).to_bytes(4, "big"),
                                          "规则:第%d手(表=%s)" % (idx + step + 1, table)),
                        pair, idx + step + 1)

        # 整段序列都不可用（典型：PP 耗尽）-> 兜底挑一个还有 PP 的技能
        if ppl:
            for sl in my_pet.get("skillSlots", []):
                sid = sl.get("skillId")
                if sid and ppl.get((st.my_active, sid), 1) > 0:
                    return (battle_fsm.Action(battle_fsm.CMD_USE_SKILL,
                                              int(sid).to_bytes(4, "big"),
                                              "规则:PP耗尽兜底"), pair, idx)
        return (None, None, None)

    def peek(self, state):
        act, _pair, _nxt = self._plan(state)
        return act

    def commit(self, state):
        act, pair, nxt = self._plan(state)
        if act is not None and pair is not None and nxt is not None:
            self._cursor[pair] = nxt
        return act

    def __call__(self, state):
        return self.peek(state)

    # ---------------------------------------------------------------- 自检
    def stats(self) -> dict:
        table_counts = {t: 0 for t in TABLES}
        vs_total = 0
        for plan in self.plans.values():
            for t in TABLES:
                if plan[t]["vs"]:
                    table_counts[t] += 1
                    vs_total += len(plan[t]["vs"])
        return {
            "package": os.path.basename(self.package),
            "pets_with_plan": len(self.plans),
            "tables": table_counts,
            "vs_rules": vs_total,
            "switch_rules": len(self.switch),
            "switch_default": len(self.switch_default),
        }


if __name__ == "__main__":
    pkgs = list_packages()
    print("可用方案 %d 个:" % len(pkgs))
    for d in pkgs[:6]:
        n = len(glob.glob(os.path.join(d, "精灵出招", "*.ini")))
        print("   %-40s 出招表 %d 只" % (os.path.basename(d), n))
    pol = ScriptPolicy()
    print("\n默认方案:", pol.package)
    st = pol.stats()
    print("  精灵 %d 只 / 对位规则 %d 条 / 切换规则 %d 条" % (
        st["pets_with_plan"], st["vs_rules"], st["switch_rules"]))
    print("  各表覆盖(含有对位规则的精灵数):", st["tables"])
    name = next(iter(pol.plans))
    print("\n样例 %s:" % name)
    for t in TABLES:
        plan = pol.plans[name][t]
        print("  [%s] 默认=%s 对位=%d" % (t, plan["default"][:5], len(plan["vs"])))
