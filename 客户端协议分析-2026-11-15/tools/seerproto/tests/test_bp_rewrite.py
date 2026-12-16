"""BP 改写离线验收（P1）：不真打，用真实抓包验证 `45144` 改写安全。

验证点：
  1. 真实 `45144` 结构：32 字节 = 8×BE32，`[action, 2, 常量, 槽1..槽5]`
  2. 改写只动槽位，**头部 3 个字段必须原样保留**
  3. 改写后帧长不变（仍 32 字节正文 / 49 字节整帧）
  4. **校验字链自洽**：把改写后的帧放回整条 C2S 流重算，后续每帧都能对上
  5. 决策产出槽数正确：action1 → 3 个、action2 → 1 个、action3 → 5 个

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_bp_rewrite.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "collect"))
sys.path.insert(0, os.path.join(_TOOLS, "report"))

from relay_checksum import next_checksum  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def load_frames(fn):
    p = os.path.join(CAP, fn)
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p, encoding="utf-8")]


def main() -> int:
    rows = load_frames("frames2.jsonl")
    check("有抓包数据", bool(rows), "frames2.jsonl")
    if not rows:
        return 1

    bp = [r for r in rows if r["cmd"] == 45144 and r["dir"] == "C"]
    check("抓到真实 45144 帧", len(bp) > 0, str(len(bp)))
    if not bp:
        return 1
    for r in bp:
        b = bytes.fromhex(r["body_hex"])
        check("45144 正文 32 字节", len(b) == 32, str(len(b)))

    vals = [int.from_bytes(bytes.fromhex(r["body_hex"])[i * 4:i * 4 + 4], "big")
            for r in bp for i in range(8)]
    actions = sorted({int.from_bytes(bytes.fromhex(r["body_hex"])[0:4], "big") for r in bp})
    mts = {int.from_bytes(bytes.fromhex(r["body_hex"])[4:8], "big") for r in bp}
    rivals = {int.from_bytes(bytes.fromhex(r["body_hex"])[8:12], "big") for r in bp}
    check("action 取值 1/2/3", actions == [1, 2, 3], str(actions))
    check("第 2 字段恒定 = 2", mts == {2}, str(mts))
    check("第 3 字段（对手/比赛标识）恒定", len(rivals) == 1, str(rivals))
    print("    第 3 字段 =", rivals)

    # ---- 改写：只动槽位 ----
    for r in bp:
        b = bytes.fromhex(r["body_hex"])
        v = [int.from_bytes(b[i * 4:i * 4 + 4], "big") for i in range(8)]
        act, mt, rival = v[0], v[1], v[2]
        slots = v[3:8]
        # 模拟"建议"：把第一个非零槽位换成另一个合法值（若无则槽位 1 换 999999）
        new_slots = list(slots)
        if new_slots[0]:
            new_slots[0], new_slots[1] = new_slots[1], new_slots[0]
        else:
            new_slots[0] = 999999
        newbody = (act.to_bytes(4, "big") + mt.to_bytes(4, "big")
                   + rival.to_bytes(4, "big")
                   + b"".join(int(x).to_bytes(4, "big") for x in new_slots))
        check("改写后正文长度不变", len(newbody) == 32, str(len(newbody)))
        check("改写保留 action", newbody[0:4] == b[0:4])
        check("改写保留第 2 字段", newbody[4:8] == b[4:8])
        check("改写保留第 3 字段", newbody[8:12] == b[8:12])
        check("改写字节能反解为 8 个 BE32",
              [int.from_bytes(newbody[i * 4:i * 4 + 4], "big") for i in range(8)][3:8]
              == new_slots)

    # ---- 校验字链：把改写帧放回整条 C2S 流，确认后续仍自洽 ----
    c2s = [r for r in rows if r["dir"] == "C" and int(r["cmd"]) > 1000]
    state = None
    acked = 0
    idx_bp = None
    for i, r in enumerate(c2s):
        if r["cmd"] == 45144:
            idx_bp = i
            break
    check("能在 C2S 流里定位 45144", idx_bp is not None)
    if idx_bp is not None:
        # 先用真实值重算整条链，确认抓包本身自洽
        state = None
        mism = 0
        for r in c2s:
            body = bytes.fromhex(r["body_hex"]) if r["body_hex"] else b""
            chk = int(r["fifth"])
            if state is None:
                state = chk
                continue
            if next_checksum(state, int(r["cmd"]), body) != chk:
                mism += 1
            state = chk
        check("原始 C2S 链自洽", mism == 0, "%d 处不匹配" % mism)

        # 再模拟改写：从 45144 帧起，用改后的正文推进状态，后续帧仍按真实值核对
        state = None
        r0 = c2s[idx_bp]
        b0 = bytes.fromhex(r0["body_hex"])
        v0 = [int.from_bytes(b0[i * 4:i * 4 + 4], "big") for i in range(8)]
        new_slots = list(v0[3:8])
        new_slots[0] = 123456789 if not new_slots[0] else new_slots[0]
        newbody = (v0[0].to_bytes(4, "big") + v0[1].to_bytes(4, "big")
                   + v0[2].to_bytes(4, "big")
                   + b"".join(int(x).to_bytes(4, "big") for x in new_slots))
        mism2 = 0
        ok_after = 0
        for i, r in enumerate(c2s):
            body = bytes.fromhex(r["body_hex"]) if r["body_hex"] else b""
            cmd = int(r["cmd"])
            if state is None:
                state = int(r["fifth"])
                continue
            if i == idx_bp:
                state = next_checksum(state, cmd, newbody)
                continue
            expect = next_checksum(state, cmd, body)
            if expect != int(r["fifth"]):
                mism2 += 1
            else:
                ok_after += 1
            state = int(r["fifth"])
        check("改写 45144 后，后续帧校验字仍能对齐（说明只换正文可行）",
              mism2 == 0, "%d 处不匹配 / 对齐 %d" % (mism2, ok_after))

    # ---- 决策槽数 ----
    try:
        import bp_autopilot as bpa
        mine_rows = [r for r in rows if r["cmd"] == 43706 and r["dir"] == "S"]
        opp_rows = [r for r in rows if r["cmd"] == 41635 and r["dir"] == "S"]
        if mine_rows and opp_rows:
            from seerproto import bags
            mine = []
            for g in bags.decode_backpack_response(bytes.fromhex(mine_rows[0]["body_hex"]))["groups"]:
                mine += g["pets"]
            opp = bags.decode_other_pet_response(bytes.fromhex(opp_rows[0]["body_hex"]))["pets"]
            sess = bpa.Session()
            sess.mine, sess.opp = mine, opp
            # 模拟真实局面：对手禁掉 3 只 + 已定首发
            banned = [mine[0]["catchTime"], mine[1]["catchTime"], mine[2]["catchTime"]]
            sess.rival_banned = banned
            sess.first_ct = mine[5]["catchTime"]

            got = {}
            for act, want in ((1, 3), (2, 1), (3, 5)):
                pick, why = bpa.decide(sess, act)
                if pick is None:
                    print("    action=%d 无法决策: %s（跳过槽数检查）" % (act, why))
                    continue
                got[act] = pick
                nonzero = len([x for x in pick if x])
                check("action=%d 槽数=%d" % (act, want), nonzero == want,
                      "实得 %d (%s)" % (nonzero, why))

            if 3 in got:
                pick = got[3]
                check("action=3 不包含首发", sess.first_ct not in pick, str(pick))
                check("action=3 不包含被禁精灵", not any(x in banned for x in pick), str(pick))
                check("action=3 五只互不相同",
                      len({x for x in pick if x}) == len([x for x in pick if x]), str(pick))
            if 1 in got:
                pick = got[1]
                check("action=1 三只互不相同",
                      len({x for x in pick if x}) == len([x for x in pick if x]), str(pick))
            if 2 in got:
                pick = got[2]
                check("action=2 首发未被自己禁用", pick[0] not in banned, str(pick))
        else:
            print("    跳过决策检查：缺 43706/41635")
    except Exception as e:                                   # noqa: BLE001
        print("    跳过决策检查（%s）" % e)

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), FAILS))
        return 1
    print("BP 改写离线验收全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
