# -*- coding: utf-8 -*-
"""离线验证：把真实对局的 S2C 帧流喂给「对战机器人决策规则」，检查生成的 C2S 是否与真实客户端一致。

规则（battle_bot 简化）：
  - 2504 开战 → 1 秒后发 2405(当前宠技能)
  - 2505 且 actorUid == 自己 → 立即发 2405(当前宠技能)
  - 2505 显示我方宠倒下（简化为出现 2407 由客户端触发）→ 由真实序列对比人工检查

对照数据：timeline_162953.json conn1（主号 11 连战，技能映射已知）
"""
import json
import sys

sys.path.insert(0, r"E:\seer研究室\work")
from battle_bot import MAIN_BATTLE_TEAM  # noqa: E402

UID = 919067599
SELF = UID.to_bytes(4, "big")


def u32(b, i=0):
    return int.from_bytes(b[i:i + 4], "big")


def load(path):
    return json.load(open(path, encoding="utf-8"))


def battle_windows(frames):
    """按 2504 → 2506 切分对局窗口（含双向帧）。"""
    wins = []
    cur = None
    for f in frames:
        if f["cmd"] == 2504 and f["dir"] == "S2C":
            cur = [f]
        elif cur is not None:
            cur.append(f)
            if f["cmd"] == 2506 and f["dir"] == "S2C":
                wins.append(cur)
                cur = None
    return wins


def simulate(window):
    """按 bot 规则从 S2C 生成 C2S 动作序列。返回 [(t, cmd, expected_body)]。"""
    actions = []
    active = 0
    for f in window:
        if f["dir"] != "S2C":
            continue
        if f["cmd"] == 2504:
            # 开战 1s 后出招
            actions.append((f["t"] + 1.0, 2405, MAIN_BATTLE_TEAM[active][1]))
        elif f["cmd"] == 2505:
            body = bytes.fromhex(f["body"])
            if body[:4] == SELF:
                actions.append((f["t"] + 0.2, 2405, MAIN_BATTLE_TEAM[active if active < len(MAIN_BATTLE_TEAM) else 0][1]))
    return actions


def main():
    d = load(r"E:\seer研究室\work\timeline_162953.json")
    total_ok = 0
    total = 0
    for ri, r in enumerate(d):
        frames = [f for f in r["frames"] if f["key_phase"] == 2]
        wins = battle_windows(frames)
        if not wins:
            continue
        print("conn%d 对局数=%d" % (ri, len(wins)))
        for wi, w in enumerate(wins[:2]):
            real = [(f["t"], f["cmd"], bytes.fromhex(f["body"]))
                    for f in w if f["dir"] == "C2S" and f["cmd"] in (2405, 2407)]
            sim = simulate(w)
            print("  局%d: 真实动作=%s" % (wi + 1,
                                          [("%8.3f" % t, c, b.hex()) for t, c, b in real]))
            print("        规则动作=%s" % [("%8.3f" % t, c, "%08X" % k) for t, c, k in sim])
            # 对比 2405 序列
            real_skills = [b for t, c, b in real if c == 2405]
            sim_skills = [k.to_bytes(4, "big") for t, c, k in sim if c == 2405]
            for i in range(min(len(real_skills), len(sim_skills))):
                total += 1
                if real_skills[i] == sim_skills[i]:
                    total_ok += 1
        print()
    print("2405 技能序列一致: %d/%d" % (total_ok, total))


if __name__ == "__main__":
    main()
