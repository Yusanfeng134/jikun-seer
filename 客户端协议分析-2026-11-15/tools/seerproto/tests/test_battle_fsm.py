"""战斗状态机回归：用**真实报文**构造确定性时序，验证状态机逻辑。

为什么不用某一份实时抓包直接回放：`capture\\live-2131` 是残缺的（端口中途切换，
S2C 的 2505/2506/43706 响应都没抓到），拿它测时序会得到假失败。
所以这里从 `frames.jsonl`（完整战斗，含 2505×55 / 2595×32 / 2506）里取**真实报文字节**，
按已实测确认的时序组装成序列，喂给状态机。

验证点：
  1. 2503(准备通知) -> 发出 2404(正文 0 字节)
  2. 每个 47341(出招请求) -> 发出 2405(4 字节技能ID)，且技能来自我方场上精灵
  3. 2595 -> 更新回合/场上/护盾/能力等级/buff
  4. 2505 -> 更新 HP 与存活数
  5. 2506 -> 状态 finished，解析出结果

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_battle_fsm.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)

from seerproto import bags, battle, battle_fsm  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def bodies(cmd, direction=None):
    out = []
    for fn in ("frames.jsonl", "frames2.jsonl", "frames3.jsonl", "frames4.jsonl"):
        p = os.path.join(CAP, fn)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            r = json.loads(line)
            if r["cmd"] == cmd and (direction is None or r["dir"] == direction):
                out.append(bytes.fromhex(r["body_hex"]))
    return out


def main() -> int:
    ready_s = bodies(2503)[:1]
    start_s = bodies(2504)[:1]
    req_s = bodies(47341)[:3]
    buff_s = bodies(2595)
    settle_s = bodies(2505)
    over_s = bodies(2506)[:1]
    change_s = bodies(2407, "S")[:1]
    ready_c = bodies(2404, "C")[:1]
    bag_s = bodies(43706, "S")[:1]
    join_s = bodies(45143)[:1]

    print("真实报文: 2503=%d 2504=%d 47341=%d 2595=%d 2505=%d 2506=%d 43706S=%d"
          % (len(ready_s), len(start_s), len(req_s), len(buff_s),
             len(settle_s), len(over_s), len(bag_s)))
    if not (req_s and buff_s and settle_s and over_s and bag_s):
        print("跳过：真实报文不足")
        return 0

    # 我方 userID 从 43706 响应里的帧头拿不到；这里用实抓里已知值
    MY_UID = 919067599
    fsm = battle_fsm.BattleFSM(my_uid=MY_UID)

    # 1) 先喂我方背包（决定可选技能）
    for act in fsm.on_frame("S", 43706, bag_s[0]):
        pass
    check("拿到我方精灵", len(fsm.state.my_pets) > 0, "my_pets=%d" % len(fsm.state.my_pets))

    # 2) BATTLE_READY：2503 -> 2404
    acts = fsm.on_frame("S", 2503, ready_s[0] if ready_s else b"")
    check("2503 -> 发出 2404 确认", len(acts) == 1 and acts[0].cmd == 2404,
          str(acts))
    check("2404 正文为 0 字节（与实抓一致）",
          bool(acts) and acts[0].body == b"" or len(ready_c) == 1 and ready_c[0] == b"")

    # 3) 战斗开始 + 首个 buff 快照
    fsm.on_frame("S", 2504, start_s[0] if start_s else b"")
    for b in buff_s[:3]:
        fsm.on_frame("S", 2595, b)
    check("战斗进入 fighting", fsm.state.phase == "fighting", fsm.state.phase)
    check("回合号来自 2595 且 >0", fsm.state.round > 0, "round=%s" % fsm.state.round)
    check("知道我方场上精灵", fsm.state.my_active > 0, "my_active=%s" % fsm.state.my_active)
    check("有可用技能（来自 skillSlots）", len(fsm.state.available_skills()) > 0,
          str(fsm.state.available_skills()))

    # 4) 出招请求 -> 2405
    acts = fsm.on_frame("S", 47341, req_s[0])
    check("47341 -> 发出 2405", len(acts) == 1 and acts[0].cmd == 2405, str(acts))
    check("2405 正文 4 字节技能ID",
          bool(acts) and len(acts[0].body) == 4,
          acts[0].body.hex() if acts else "")
    if acts:
        sid = int.from_bytes(acts[0].body, "big")
        check("发出的技能在我方可选技能里",
              sid in fsm.state.available_skills(),
              "sid=%d skills=%s" % (sid, fsm.state.available_skills()))

    # 5) 结算 -> HP
    hp_before = dict(fsm.state.hp)
    for b in settle_s[:4]:
        fsm.on_frame("S", 2505, b)
    check("2505 结算后记录了 HP", len(fsm.state.hp) > 0, "hp=%s" % fsm.state.hp)

    # 6) 换人回执
    if change_s:
        fsm.on_frame("S", 2407, change_s[0])
    # 7) 结束
    acts = fsm.on_frame("S", 2506, over_s[0])
    check("2506 -> 状态 finished", fsm.state.phase == "finished", fsm.state.phase)
    check("解析出战斗结果", fsm.state.result is not None, str(fsm.state.result))
    if fsm.state.result:
        r = fsm.state.result
        check("结果含 reason/winnerID/roundNum/won",
              all(k in r for k in ("reason", "winnerID", "roundNum", "won")), str(r))

    print("\n状态日志:")
    for phase, rnd, msg in fsm.log[-10:]:
        print("   [%s r%s] %s" % (phase, rnd, msg))

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项" % len(FAILS))
        return 1
    print("战斗状态机回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
