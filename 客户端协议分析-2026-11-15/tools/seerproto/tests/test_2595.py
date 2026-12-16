"""2595 NOTE_BATTLE_BUFF 解码回归：用已抓的真实帧验证零残留。

结构（静态分析 §4.5）：[BE32 turn][BE32 n] + n×BattleStageInfo
  BattleStageInfo = stageId + BattlePlayerInfo × 2
  BattlePlayerInfo = playerId, catchTime, commonShield, constantShield,
                     c1+u8[], c2×12(能力等级), c3×BattleBuffInfo,
                     c4×BattleYinJiInfo, c5×8(飘字)

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_2595.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)

from seerproto import battle  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def load_frames():
    rows = []
    for fn in ("frames.jsonl", "frames2.jsonl", "frames3.jsonl", "frames4.jsonl"):
        p = os.path.join(CAP, fn)
        if os.path.exists(p):
            rows += [json.loads(line) for line in open(p, encoding="utf-8")]
    return rows


def main() -> int:
    rows = load_frames()
    bodies = [bytes.fromhex(r["body_hex"]) for r in rows if r["cmd"] == 2595]
    print("2595 帧数: %d" % len(bodies))
    if not bodies:
        print("跳过：没有 2595 帧")
        return 0

    ok = 0
    bad = []
    turns = set()
    stage_names = set()
    for b in bodies:
        d = battle.decode_battle_stage_info(b)
        if d["complete"] and not d.get("error"):
            ok += 1
            turns.add(d["turn"])
            for st in d["stages"]:
                stage_names.add(st["stageName"])
        else:
            bad.append((len(b), d.get("error"), d.get("parsed_bytes")))

    check("全部 2595 帧零残留解完", ok == len(bodies),
          "成功 %d / %d，失败样本 %s" % (ok, len(bodies), bad[:3]))
    check("回合号跨度合理（>=10 个不同值）", len(turns) >= 10, "实际 %d" % len(turns))
    check("至少识别出 6 种阶段", len(stage_names) >= 6, str(sorted(stage_names)))

    # 可读摘要
    big = [b for b in bodies if len(b) > 7000]
    if big:
        d = battle.summarize_stage_info(big[0])
        st = d["stages"][0]
        check("摘要：阶段有 stageId/stageName", "stageId" in st and st["stageName"] != "?")
        p = st["p1"]
        check("摘要：playerId 与 catchTime 合理",
              p["playerId"] > 1000 and p["catchTime"] > 1_000_000,
              "playerId=%s catchTime=%s" % (p["playerId"], p["catchTime"]))
        check("摘要：buff 命名机制可用（2328 应解析出中文）",
              battle._effect_name(2328) != "buff#2328",
              battle._effect_name(2328))
        check("摘要：至少一侧的 buff 全部有名字",
              any(all(not x["name"].startswith("buff#") for x in side["buffs"])
                  for st in d["stages"] for side in (st["p1"], st["p2"])),
              "p1=%s p2=%s" % ([x["name"][:10] for x in st["p1"]["buffs"][:3]],
                               [x["name"][:10] for x in st["p2"]["buffs"][:3]]))

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项" % len(FAILS))
        return 1
    print("2595 回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
