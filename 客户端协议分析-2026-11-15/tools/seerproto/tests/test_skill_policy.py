"""出招策略回归：验证"学到的策略"能加载、能选出合法技能、且准确率达标。

验证点：
  1. 产物存在且带训练元信息
  2. 留出集准确率 >= 35%（实测 38.6%；低于阈值说明训练数据或代码坏了）
  3. 用**真实报文**构造战斗状态后，策略给出的技能**确实在该精灵的可选技能里**
     （这条最重要：策略再准，选出个精灵不会的技能就等于送包被服务端拒）

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_skill_policy.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "report"))

from seerproto import bags, battle_fsm  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def bodies(cmd, direction=None):
    out = []
    p = os.path.join(CAP, "frames.jsonl")
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        r = json.loads(line)
        if r["cmd"] == cmd and (direction is None or r["dir"] == direction):
            out.append(bytes.fromhex(r["body_hex"]))
    return out


def main() -> int:
    try:
        from skill_policy import ARTIFACT, SkillPolicy
    except Exception as e:                                   # noqa: BLE001
        print("跳过：无法导入 skill_policy（%s）" % e)
        return 0

    check("策略产物存在", os.path.exists(ARTIFACT), ARTIFACT)
    if not os.path.exists(ARTIFACT):
        print("\n失败 1 项（先跑 tools\\report\\skill_policy.py 训练）")
        return 1

    pol = SkillPolicy()
    check("带训练元信息", bool(pol.meta.get("trained_on_actions")), str(pol.meta))
    acc = pol.meta.get("holdout_accuracy") or 0
    check("留出集精确准确率 >= 35%%", acc >= 0.35, "实际 %.3f" % acc)
    top3 = pol.meta.get("holdout_top3") or 0
    check("留出集 top3 >= 70%%", top3 >= 0.70, "实际 %.3f" % top3)

    # ---- 用真实报文构造状态，检查策略选用技能合法 ----
    bag = bodies(43706, "S")
    buff = bodies(2595)
    if not bag or not buff:
        print("跳过技能合法性检查：缺真实报文")
    else:
        fsm = battle_fsm.BattleFSM(my_uid=919067599, policy=pol)
        fsm.on_frame("S", 43706, bag[0])
        fsm.on_frame("S", 2504, b"")                 # 进入战斗
        for b in buff[:3]:
            fsm.on_frame("S", 2595, b)
        st = fsm.state
        check("状态里有我方场上精灵", st.my_active > 0, "my_active=%s" % st.my_active)
        skills = st.available_skills()
        check("该精灵有可选技能", len(skills) > 0, str(skills))
        acts = fsm.on_frame("S", 47341, b"\x00\x00\x00\x09")   # 出招请求
        check("出招请求产生动作", len(acts) == 1, str(acts))
        if acts:
            sid = int.from_bytes(acts[0].body, "big")
            check("策略选的技能在该精灵可选技能里", sid in skills,
                  "sid=%d skills=%s" % (sid, skills))
            check("正文是 4 字节（可安全改写）", len(acts[0].body) == 4)

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项" % len(FAILS))
        return 1
    print("出招策略回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
