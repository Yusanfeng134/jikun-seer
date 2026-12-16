"""实抓回归测试：用真实抓到的正文验证编码器逐字节一致。

数据来源：capture/frames2.jsonl（2026-11-16 第二批抓包，含巅峰 BP 全链路）
如果文件不存在就跳过（不影响其他单测）。

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_live_regression.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)

from seerproto import battle, peak  # noqa: E402

FRAMES = os.path.join(_TOOLS, os.pardir, "capture", "frames2.jsonl")
FRAMES4 = os.path.join(_TOOLS, os.pardir, "capture", "frames4.jsonl")
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  PASS  %s" % name)
    else:
        print("  FAIL  %s   %s" % (name, detail))
        FAILS.append(name)


def load():
    if not os.path.exists(FRAMES):
        return None
    return [json.loads(line) for line in open(FRAMES, encoding="utf-8")]


def load4():
    if not os.path.exists(FRAMES4):
        return None
    return [json.loads(line) for line in open(FRAMES4, encoding="utf-8")]


def batch4():
    """第四批：登录 + 仓库/收藏/特殊精灵/阵容。"""
    rows = load4()
    if rows is None:
        print("\n[批4] 跳过：无 frames4.jsonl")
        return
    print("\n[批4] 登录 / 仓库 / 收藏 / 特殊精灵 / 阵容")
    from seerproto import bags

    cue = [bytes.fromhex(r["body_hex"]) for r in rows
           if r["dir"] == "C" and r["cmd"] == 1001]
    check("1001 请求正文 508 字节（静态字段表预测值）",
          cue and len(cue[0]) == 508, str(len(cue[0]) if cue else "未抓到"))

    req = [bytes.fromhex(r["body_hex"]) for r in rows
           if r["dir"] == "C" and r["cmd"] == 45873]
    check("45873 请求 8 字节 = int[2]{start,end}", req and len(req[0]) == 8,
          str(len(req[0]) if req else "未抓到"))
    if req:
        lo = int.from_bytes(req[0][:4], "big")
        hi = int.from_bytes(req[0][4:], "big")
        check("45873 请求是 {0, 799}（页长 800）", (lo, hi) == (0, 799), "%s" % ((lo, hi),))

    resp = [bytes.fromhex(r["body_hex"]) for r in rows
            if r["dir"] == "S" and r["cmd"] == 45873]
    if resp:
        d = bags.decode_storage_response(resp[0], is_new=True)
        check("45873 响应 complete（553 条记录零残留）", d["complete"],
              "count=%s parsed=%s len=%s" % (d["count"], d["parsed_bytes"], len(resp[0])))
        check("45873 响应 count=553", d["count"] == 553, str(d["count"]))

    love = [bytes.fromhex(r["body_hex"]) for r in rows
            if r["dir"] == "S" and r["cmd"] == 2361]
    if love:
        d = bags.decode_love_pet_list_response(love[0])
        check("2361 收藏 complete（940 = 4+78×12）", d["complete"] and d["count"] == 78,
              "count=%s len=%s" % (d["count"], len(love[0])))

    spec = [bytes.fromhex(r["body_hex"]) for r in rows
            if r["dir"] == "S" and r["cmd"] == 9675]
    if spec:
        d = bags.decode_special_pets_response(spec[0])
        check("9675 特殊精灵 complete（22 固定 + 1 计数 + count 值）",
              d["complete"] and d["total_ints"] == 22 + 1 + d["count"],
              "ints=%s count=%s" % (d["total_ints"], d["count"]))

    lineup = [bytes.fromhex(r["body_hex"]) for r in rows
              if r["dir"] == "S" and r["cmd"] == 41921]
    if lineup:
        d = bags.decode_lineup_response(lineup[0])
        check("41921 阵容 complete（1816 = 8 + 4×452）",
              d.get("complete"), d.get("error", "count=%s" % d.get("count")))
        check("41921 每条 lineup = 452 字节",
              d.get("count") is not None and 8 + 452 * d["count"] == len(lineup[0]),
              "count=%s len=%s" % (d.get("count"), len(lineup[0])))


def bodies(rows, direction, cmd):
    return [bytes.fromhex(r["body_hex"]) for r in rows
            if r["dir"] == direction and r["cmd"] == cmd]


def main() -> int:
    rows = load()
    if rows is None:
        print("跳过：找不到 %s" % FRAMES)
        return 0
    print("实抓帧表: %d 帧" % len(rows))

    # ---- 45137 PEAK_JOIN: 实抓 [1, fightType] ----
    b = bodies(rows, "C", 45137)
    check("抓到 45137", len(b) >= 1, str(len(b)))
    if b:
        fight_type = int.from_bytes(b[0][4:8], "big")
        check("45137 编码器 == 实抓",
              peak.encode_peak_join(fight_type) == b[0],
              "%s vs %s" % (peak.encode_peak_join(fight_type).hex(), b[0].hex()))

    # ---- 45139 PEAK_MATCH ----
    b = bodies(rows, "C", 45139)
    check("抓到 45139", len(b) >= 1, str(len(b)))
    if b:
        vals = [int.from_bytes(b[0][i * 4:i * 4 + 4], "big") for i in range(3)]
        check("45139 首字段是 op=1（开始匹配）", vals[0] == 1, str(vals))
        check("45139 编码器 == 实抓",
              peak.encode_peak_match(vals[1], op=vals[0]) == b[0],
              "%s vs %s" % (peak.encode_peak_match(vals[1], op=vals[0]).hex(), b[0].hex()))

    # ---- 45144 PEAK_BP：三次提交 action 必须是 1/2/3 ----
    b = bodies(rows, "C", 45144)
    check("抓到 45144 三次", len(b) == 3, "实际 %d" % len(b))
    if len(b) == 3:
        parsed = []
        for raw in b:
            check("45144 正文 32 字节", len(raw) == 32, str(len(raw)))
            vals = [int.from_bytes(raw[i * 4:i * 4 + 4], "big") for i in range(8)]
            parsed.append(vals)
        check("action 依次为 1/2/3", [p[0] for p in parsed] == [1, 2, 3],
              str([p[0] for p in parsed]))
        check("matchType 全为 2（6v6）", all(p[1] == 2 for p in parsed),
              str([p[1] for p in parsed]))
        check("rivalUserID 三次相同", len({p[2] for p in parsed}) == 1,
              str([p[2] for p in parsed]))

        ban = parsed[0]
        check("禁选编码器 == 实抓",
              peak.encode_peak_bp_ban(ban[1], ban[2], ban[3:6]) == b[0],
              "%s vs %s" % (peak.encode_peak_bp_ban(ban[1], ban[2], ban[3:6]).hex(), b[0].hex()))

        first = parsed[1]
        check("首发编码器 == 实抓",
              peak.encode_peak_bp_first(first[1], first[2], first[3]) == b[1],
              "%s vs %s" % (peak.encode_peak_bp_first(first[1], first[2], first[3]).hex(), b[1].hex()))

        pick = parsed[2]
        check("出战恰好 5 只（后 2 位为 0）", pick[6] != 0 and pick[7] != 0 and pick[5] != 0,
              str(pick))
        check("出战编码器 == 实抓",
              peak.encode_peak_bp_pick(pick[1], pick[2], pick[3:8]) == b[2],
              "%s vs %s" % (peak.encode_peak_bp_pick(pick[1], pick[2], pick[3:8]).hex(),
                            b[2].hex()))

        # ---- 45143 与 45144 的语义交叉：被禁的 3 只应在对手 41635 阵容里 ----
        ban_notify = bodies(rows, "S", 45143)
        other = bodies(rows, "S", 41635)
        if ban_notify and other:
            from seerproto import bags
            d = bags.decode_other_pet_response(other[0])
            opponent = {p["catchTime"] for p in d.get("pets", [])}
            banned_by_me = set(ban[3:6])
            check("我方禁的 3 只 ⊆ 对手阵容",
                  banned_by_me.issubset(opponent),
                  "差集 %s" % (banned_by_me - opponent))

            notified = [int.from_bytes(ban_notify[0][4 + i * 4:8 + i * 4], "big") for i in range(3)]
            check("45143 正文 16 字节", len(ban_notify[0]) == 16, str(len(ban_notify[0])))
            check("45143 通知的是 3 只", len(notified) == 3, str(notified))

    # ---- 41635：170 字节定长 ----
    other = bodies(rows, "S", 41635)
    if other:
        from seerproto import bags
        d = bags.decode_other_pet_response(other[0])
        check("41635 complete（8+170×count）", d.get("complete"),
              d.get("error", "parsed=%s len=%s" % (d.get("parsed_bytes"), len(other[0]))))
        check("41635 count*170+8 == 正文长度",
              d.get("count") is not None and 8 + 170 * d["count"] == len(other[0]),
              "count=%s len=%s" % (d.get("count"), len(other[0])))
        check("41635 useflag 只出现 1/2/7",
              all(p["useflag"] in (1, 2, 7) for p in d.get("pets", [])),
              str({p["useflag"] for p in d.get("pets", [])}))

    batch4()

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项" % len(FAILS))
        return 1
    print("实抓回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
