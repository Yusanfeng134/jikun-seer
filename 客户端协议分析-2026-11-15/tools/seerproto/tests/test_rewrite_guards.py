"""改写闸门回归测试（离线）：验证四道闸门，防止"发非法动作"导致掉线。

背景：2026-11-17 的多次掉线，本质都是"我们发了服务器认为非法的动作"。
每一类都被固化成一道闸门，这个测试保证它们不会被以后的改动悄悄放开。

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_rewrite_guards.py
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "collect"))
sys.path.insert(0, os.path.join(_TOOLS, "report"))

import battle_autopilot as ba  # noqa: E402
from seerproto import battle_fsm  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


class FakeState:
    def __init__(self):
        self.round = 5
        self.irregular_round = -1
        self.active_confirmed_round = 5


class FakeRelay:
    def __init__(self):
        self.used_this_round = False


def main() -> int:
    st = FakeState()
    rl = FakeRelay()

    # 闸门 1：默认只允许 2405，不允许改写换人
    check("允许改写技能 2405", ba.rewrite_allowed(st, rl, 2405))
    check("禁止改写换人 2407（ALLOW_SWITCH 默认关）",
          not ba.rewrite_allowed(st, rl, 2407))
    check("禁止改写其它命令 2406", not ba.rewrite_allowed(st, rl, 2406))

    # 闸门 2：每回合只改一次
    rl.used_this_round = True
    check("本回合已改过一次 -> 不再改", not ba.rewrite_allowed(st, rl, 2405))
    rl.used_this_round = False

    # 闸门 3：换人/道具回合不改
    st.irregular_round = 5
    check("本回合出现过换人/道具 -> 不改", not ba.rewrite_allowed(st, rl, 2405))
    st.irregular_round = -1

    # 闸门 4：场上精灵必须由服务端在本回合确认过
    st.active_confirmed_round = 4
    check("本回合没有 2595 确认场上精灵 -> 不改", not ba.rewrite_allowed(st, rl, 2405))
    st.active_confirmed_round = 5
    check("确认过 -> 允许改写", ba.rewrite_allowed(st, rl, 2405))

    # 回合推进后，旧确认自动失效
    st.round = 6
    check("进入新回合但还没 2595 -> 不改（防用过期 my_active）",
          not ba.rewrite_allowed(st, rl, 2405))

    # 真实状态机联动：2595 会更新 active_confirmed_round；2407 会置 irregular
    fsm = battle_fsm.BattleFSM(my_uid=919067599)
    fsm.state.round = 7
    check("初始未确认", fsm.state.active_confirmed_round != 7)
    fsm.on_frame("C", 2407, (12345678).to_bytes(4, "big"))
    check("客户端换人请求 -> 本回合禁止改写", fsm.state.irregular_round == 7)
    check("客户端换人请求不直接改 my_active",
          fsm.state.my_active != 12345678,
          "my_active=%s" % fsm.state.my_active)
    check("而已记录 pending_switch_to", fsm.state.pending_switch_to == 12345678)

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), FAILS))
        return 1
    print("改写闸门回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
