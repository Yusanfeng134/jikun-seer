"""用已抓的真实数据验证实时渲染逻辑（不需要再玩一局）。

把 frames2.jsonl（巅峰 BP 局）与 frames.jsonl（战斗局）的帧喂进 live_assistant 的
状态机，然后打印渲染结果 —— 证明"实时视图"在遇到 BP/战斗数据时能正确显示。

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\report\\test_live_render.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "report"))
sys.path.insert(0, os.path.join(_TOOLS, "collect"))

from seerproto import framing  # noqa: E402
import live_assistant as la  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")


def frames_from_jsonl(path):
    out = []
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        raw = (int(r["len"]).to_bytes(4, "big")
               + bytes([r["ver"]]) if r["ver"] < 256 else b"")
        # 直接按 header 字段重建 Frame，避免再解一遍字节
        body = bytes.fromhex(r["body_hex"])
        hdr = framing.Header(length=r["len"], version=r["ver"], cmd=r["cmd"],
                             user_id=r["userID"], result=r["fifth"])
        out.append((r["dir"], framing.Frame(header=hdr, body=body, raw=b"")))
    return out


def main() -> int:
    fails = []

    # 1) BP 局
    p2 = os.path.join(CAP, "frames2.jsonl")
    if os.path.exists(p2):
        st = la.State()
        la.feed_frames(st, frames_from_jsonl(p2))
        view = la.render(st, CAP, 1)
        print("=" * 78)
        print("【巅峰 BP 局】实时视图渲染结果")
        print("=" * 78)
        print(view)
        if not st.bp.get(1) or not st.bp.get(3):
            fails.append("BP 三步未全部识别")
        if not st.opponent:
            fails.append("对手阵容未识别")
        print()
    else:
        print("跳过 BP 局：缺 frames2.jsonl")

    # 2) 战斗局
    p1 = os.path.join(CAP, "frames.jsonl")
    if os.path.exists(p1):
        st = la.State()
        la.feed_frames(st, frames_from_jsonl(p1))
        view = la.render(st, CAP, 1)
        print("=" * 78)
        print("【战斗局】实时视图渲染结果")
        print("=" * 78)
        print(view)
        if st.round is None:
            fails.append("战斗回合未识别")
        if st.result is None:
            fails.append("战斗结果未识别")
        print()
    else:
        print("跳过战斗局：缺 frames.jsonl")

    print("=" * 78)
    if fails:
        print("失败：%s" % "；".join(fails))
        return 1
    print("实时渲染验证通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
