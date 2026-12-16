"""规则引擎 v2 回归：5 张表 + 事件驱动 + 指令归一化。

对应重聚的原生语义（见 `重聚实现分析-2026-11-17.md`）：
  * 每只精灵 5 张表：循环 / 登场 / 击杀 / 中切登场 / 死切登场
  * 指令：技能ID、1~5（第 N 技能槽）、>=100000（技能石，选首个 ID>100000 的技能）、
          切走 / 特判切走（换人）、hp / pp（用道具）
  * 游标按 (表, 我方实例, 对手实例) 隔离；事件被消费后回到 loop

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_script_policy.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "report"))

from seerproto import battle_fsm  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def build_state(policy=None):
    """用真实背包缓存造状态（真实技能槽）。"""
    fsm = battle_fsm.BattleFSM(my_uid=919067599, policy=policy)
    cache_path = os.path.join(CAP, "my_pets_cache.json")
    if not os.path.exists(cache_path):
        return None, None
    cache = json.load(open(cache_path, encoding="utf-8"))
    for ct, p in cache.items():
        fsm.state.my_pets[int(ct)] = {
            "id": p["id"], "catchTime": int(ct), "level": p.get("level", 0),
            "name": p.get("name", ""),
            "skillSlots": [{"skillId": x} for x in p.get("skills", [])],
        }
    if not fsm.state.my_pets:
        return None, None
    st = fsm.state
    st.my_active = next(iter(st.my_pets))
    st.opp_active = 1
    st.opp_pets = {1: {"id": 3637, "catchTime": 1}}
    st.phase = "fighting"
    st.round = 1
    return fsm, st


def main() -> int:
    try:
        from script_policy import (ScriptPolicy, list_packages, default_package,
                                   TABLES, STONE_THRESHOLD, ITEM_FOR_TOKEN)
    except Exception as e:                                   # noqa: BLE001
        print("无法导入 script_policy:", e)
        return 1

    check("能找到方案包", len(list_packages()) > 0, str(len(list_packages())))
    pol = ScriptPolicy()
    st_info = pol.stats()
    print("  默认方案:", st_info["package"])
    print("  精灵 %d 只 / 对位规则 %d 条 / 切换规则 %d 条"
          % (st_info["pets_with_plan"], st_info["vs_rules"], st_info["switch_rules"]))
    print("  各表覆盖:", st_info["tables"])

    check("解析出 5 张表", all(t in st_info["tables"] for t in TABLES), str(TABLES))
    check("每张表都有覆盖",
          all(st_info["tables"][t] > 0 for t in TABLES), str(st_info["tables"]))
    check("有五张表的方案", max(st_info["tables"].values()) >= 10, str(st_info["tables"]))

    fsm, st = build_state(pol)
    if st is None:
        print("跳过行为检查：没有背包缓存")
    else:
        # 选一只有完整 5 表的精灵
        name = ""
        for nm, plan in pol.plans.items():
            if all(plan[t]["default"] for t in TABLES):
                name = nm
                break
        if not name:
            name = next(iter(pol.plans))
        ct = next((k for k, p in st.my_pets.items()
                   if pol.id2name.get(p["id"]) == name), None)
        check("选中我方有表的精灵", ct is not None, name)
        if ct:
            st.my_active = ct

            # ---- 表选择 ----
            for ev, want in (("loop", "循环"), ("kill", "击杀"), ("enter", "登场"),
                             ("mid_switch", "中切登场"), ("death_switch", "死切登场")):
                st.event = ev
                check("事件 %-12s -> 表 %s" % (ev, want), pol.table_of(ev) == want,
                      pol.table_of(ev))

            # 每张表都能取到序列
            seqs = {}
            for t in TABLES:
                sq = pol.sequence_for(name, 3637, t)
                seqs[t] = sq
                check("表 [%s] 能取到序列" % t, len(sq) > 0, str(sq[:5]))

            # ---- 指令归一化 ----
            slots = [s["skillId"] for s in st.my_active_pet().get("skillSlots", [])]
            ok = True
            for n in range(1, min(5, len(slots)) + 1):
                kind, sid = pol.resolve_token(n, st)
                if kind != "skill" or sid != slots[n - 1]:
                    ok = False
            check("1~5 解析为第 N 技能槽", ok, str(slots))

            # 真实配置里不一定有技能石技能，用伪造精灵验证分支
            _fake_ct = 999000111
            st.my_pets[_fake_ct] = {
                "id": 999001, "catchTime": _fake_ct, "level": 100, "name": "测试精灵",
                "skillSlots": [{"skillId": 11111}, {"skillId": 100001},
                               {"skillId": 100002}, {"skillId": 22222},
                               {"skillId": 33333}],
            }
            _saved = st.my_active
            st.my_active = _fake_ct
            kind, sid = pol.resolve_token(STONE_THRESHOLD, st)
            check("技能石(1000001) 解析为首个 ID>100000 的技能",
                  kind == "skill" and sid == 100001, str(sid))
            kind, sid = pol.resolve_token(5, st)
            check("伪造精灵的 5 解析为第 5 槽", kind == "skill" and sid == 33333, str(sid))
            st.my_active = _saved

            kind, _ = pol.resolve_token("切走", st)
            check("切走 -> 换人", kind == "switch")
            kind, _ = pol.resolve_token("特判切走", st)
            check("特判切走 -> 换人", kind == "switch")
            kind, val = pol.resolve_token("hp", st)
            check("hp -> 用回血道具",
                  kind == "item" and val[1] == ITEM_FOR_TOKEN["hp"], str(val))
            kind, val = pol.resolve_token("pp", st)
            check("pp -> 用回 PP 道具",
                  kind == "item" and val[1] == ITEM_FOR_TOKEN["pp"], str(val))

            # ---- peek / commit（游标不该被刷新推进）----
            st.event = "loop"
            pol._cursor.clear()
            pol._last_pair = None
            a1 = pol.peek(st)
            a2 = pol.peek(st)
            check("连续 peek 不推进游标", a1 is not None and a2 is not None
                  and a1.body == a2.body,
                  "%s / %s" % (a1.body.hex() if a1 else None, a2.body.hex() if a2 else None))
            pol.commit(st)
            a3 = pol.peek(st)
            check("commit 后前进一步", a3 is not None and a1 is not None
                  and a3.body != a1.body,
                  "%s -> %s" % (a1.body.hex() if a1 else None, a3.body.hex() if a3 else None))

            # ---- 游标按表隔离 ----
            pol._cursor.clear()
            pol._last_pair = None
            st.event = "kill"
            pol.peek(st)
            key_kill = next(iter(pol._cursor)) if pol._cursor else None
            st.event = "loop"
            pol.peek(st)
            keys = set(pol._cursor)
            check("不同表使用不同游标", key_kill is not None and len(keys) >= 2,
                  str(keys))

            # ---- 事件被消费后回到 loop（状态机联动）----
            fsm.state.event = "kill"
            fsm.state.round = 5
            fsm.on_frame("C", 2405, (slots[0]).to_bytes(4, "big"))
            check("我方出招后事件回到 loop", fsm.state.event == "loop",
                  fsm.state.event)

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), FAILS))
        return 1
    print("规则引擎 v2 回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
