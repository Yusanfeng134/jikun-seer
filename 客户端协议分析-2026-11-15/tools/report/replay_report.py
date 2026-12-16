"""回放解析器：把一份抓包转成"这一局发生了什么"的可读报告。

用法：
    python replay_report.py C:\\pktcap\\seer.pcapng                 # 直接吃 pcapng
    python replay_report.py C:\\pktcap\\seer.pcapng --out r.md
    python replay_report.py capture\\game2.bin                      # 也支持 parse_pcapng 的流文件

输出：Markdown 报告，包含
  1) 会话概览（时长/帧数/方向/校验字命中率）
  2) 登录与库存（1001 / 43706 / 45873 / 2361 / 9675 / 41921 / 2301）
  3) 巅峰 BP 全过程（45137 → 45139 → 45144×3 → 45143），精灵用名字显示
  4) 对手阵容（41635 → 名字/等级/HP/useflag）
  5) 战斗回合（2505 的 AttackValue：技能名/伤害/血量）+ 换人(2407) + 道具(2406)
  6) 结果（2506：reason 文案 / winnerID 是否本人 / 回合数）
  7) 未识别命令统计
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "collect"))

from seerproto import bags, battle, commands, framing, peak  # noqa: E402

try:
    from names import pet_name, skill_name, stats as name_stats  # noqa: E402
except ImportError:                                    # pragma: no cover
    def pet_name(pid):
        return "精灵#%d" % pid

    def skill_name(sid):
        return "技能#%d" % sid

    def name_stats():
        return {}


# ---------------------------------------------------------------------------
# 取帧：pcapng → 按方向重组 → 对齐 → 帧列表（带近似时间戳）
# ---------------------------------------------------------------------------
def read_stream_file(path):
    data = open(path, "rb").read()
    pieces = []
    pos, n = 0, len(data)
    while pos + 13 <= n:
        ts = int.from_bytes(data[pos:pos + 8], "little")
        direction = chr(data[pos + 8])
        length = int.from_bytes(data[pos + 9:pos + 13], "big")
        pos += 13
        if length > 64 * 1024 * 1024 or pos + length > n:
            break
        pieces.append((ts, direction, data[pos:pos + length]))
        pos += length
    return pieces


def read_pcapng(path, port=1201):
    from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,
                              parse_interfaces, parse_tcp)
    data = open(path, "rb").read()
    ifaces = parse_interfaces(data)
    myips = local_ips()
    directed = {}     # (src,sport,dst,dport) -> {seq: payload}
    seq_ts = {}       # (key, seq) -> ts
    seen = set()
    for ts, iface, pkt in parse_epb(data, ifaces):
        got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
        if not got:
            continue
        src, sport, dst, dport, seq, payload = got
        if port not in (sport, dport) or not payload:
            continue
        k = (src, sport, dst, dport, seq, len(payload))
        if k in seen:          # pktmon 多组件重复抓同一包
            continue
        seen.add(k)
        directed.setdefault((src, sport, dst, dport), {})[seq] = payload
        seq_ts[((src, sport, dst, dport), seq)] = ts

    pieces = []
    for key, seqs in directed.items():
        src, sport, dst, dport = key
        direction = "C" if src in myips else "S"
        base = min(seqs)
        spans = sorted((s - base, s - base + len(v)) for s, v in seqs.items())
        runs = []
        st, en = spans[0]
        for a, b in spans[1:]:
            if a > en:
                runs.append((st, en))
                st, en = a, b
            else:
                en = max(en, b)
        runs.append((st, en))
        for st, en in runs:
            if en - st < 17:
                continue
            buf = bytearray(en - st)
            ts0 = None
            for s, payload in seqs.items():
                a, b = s - base, s - base + len(payload)
                lo, hi = max(a, st), min(b, en)
                if hi > lo:
                    buf[lo - st:hi - st] = payload[lo - a:hi - a]
                    if ts0 is None:
                        ts0 = seq_ts.get((key, s))
            pieces.append((ts0 or 0, direction, bytes(buf)))
    pieces.sort(key=lambda x: x[0])
    return pieces


def frames_of(pieces):
    """逐段对齐并切帧，返回 [(ts, dir, cmd, body, header)]"""
    from decode_capture import resync
    out = []
    for ts, direction, piece in pieces:
        vers = (0x31,) if direction == "C" else (0x3E, 0x01)
        _off, frames, _score, _meta = resync(piece, vers)
        for f in frames:
            out.append((ts, direction, f.header.cmd, f.body, f.header))
    return out


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
REASON_TEXT = {
    1: "对方中途退出", 2: "操作超时", 3: "平局", 4: "系统错误", 5: "逃跑",
    6: "捕捉成功报告(PVE)", 7: "切磋结束", 8: "认输", 9: "其它结束",
}


def build(events, src_name, has_ts=True):
    L = []
    add = L.append
    cmds = Counter((e[1], e[2]) for e in events)
    self_uid = None
    for _ts, d, _c, _b, h in events:
        if d == "C" and h.user_id:
            self_uid = h.user_id
            break

    # ---- 概览 ----
    ts_list = [e[0] for e in events if e[0]]
    span = (max(ts_list) - min(ts_list)) / 1e6 if ts_list else 0
    add("# 回放报告：%s\n" % os.path.basename(src_name))
    add("- 解析帧数：**%d**（C2S %d / S2C %d）"
        % (len(events), sum(n for (d, _), n in cmds.items() if d == "C"),
           sum(n for (d, _), n in cmds.items() if d == "S")))
    if has_ts and span > 1.0:
        add("- 时间跨度：%.1f 秒" % span)
    else:
        add("- 时间跨度：**不可用**（输入是合并后的流文件，缺逐包时间戳；"
            "跨方向时序不可靠，要看时序请直接喂 pcapng）")
    add("- 我方 userID：`%s`" % (self_uid if self_uid else "未识别"))

    # 我方 catchTime → 精灵信息（来自 43706 背包响应），用于给 BP 的 catchTime 附名字
    my_pets = {}
    for _ts, d, cmd, body, _h in events:
        if d == "S" and cmd == 43706:
            r = bags.decode_backpack_response(body)
            for g in r["groups"]:
                for p in g["pets"]:
                    my_pets[p["catchTime"]] = p

    def my_pet_label(cth):
        p = my_pets.get(cth)
        if not p:
            return "?"
        return pet_name(p["id"])

    # 输入若是合并后的流文件（无逐包时间戳），跨方向时序不可靠 →
    # 这里按"业务逻辑顺序"重排一次，至少让报告读起来是对的。
    if not has_ts:
        def logical_key(e):
            _ts, d, cmd, body, _h = e
            if cmd == 45137:
                return (0, 0, 0)
            if cmd == 45139:
                return (0, 1, 0)
            if cmd == 45144:
                act = int.from_bytes(body[:4], "big") if len(body) >= 4 else 0
                return (0, 2, act)
            if cmd == 45143:
                return (0, 3, 0)
            if cmd == 41635:
                return (0, 4, 0)
            if cmd == 43706:
                return (0, 5, 0)
            if cmd in (2405, 2406, 2407):
                return (1, 0 if d == "C" else 1, 0)
            if cmd == 2505:
                try:
                    rnd = battle.decode_use_skill_info(body)["round"] or 0
                except Exception:  # noqa: BLE001
                    rnd = 0
                return (1, 2, rnd)
            if cmd == 2506:
                return (1, 9, 0)
            return (9, 0, 0)
        events = sorted(events, key=logical_key)
    if name_stats():
        add("- 名字表：精灵 %d / 技能 %d" % (name_stats()["pet_names"],
                                          name_stats()["skill_names"]))
    add("")

    # ---- 登录与库存 ----
    add("## 登录与库存\n")
    rows = []
    for cmd, label in ((1001, "登录 LOGIN_IN"), (43706, "背包全量"),
                       (45873, "仓库查询"), (45543, "仓库(旧)"),
                       (2361, "收藏列表"), (9675, "特殊精灵"),
                       (41921, "阵容查询"), (2301, "精灵详情"),
                       (41635, "他人精灵")):
        c = cmds.get(("C", cmd), 0)
        s = cmds.get(("S", cmd), 0)
        if c or s:
            rows.append("| %s | `%d` | %d | %d |" % (label, cmd, c, s))
    if rows:
        add("| 功能 | 命令 | C2S | S2C |")
        add("|---|---|---|---|")
        L.extend(rows)
    else:
        add("（本段抓包里没有登录/库存相关请求）")
    add("")

    # 背包/仓库规模
    for _ts, d, cmd, body, _h in events:
        if d != "S":
            continue
        if cmd == 43706:
            r = bags.decode_backpack_response(body)
            add("- **背包**：%s（正文 %d 字节，%s）"
                % (" + ".join("%s %d 只" % (g["which"], g["count"]) for g in r["groups"]),
                   len(body), "完整" if r["complete"] else "有残留"))
        elif cmd == 45873:
            r = bags.decode_storage_response(body, is_new=True)
            add("- **仓库**：%d 条（正文 %d 字节，%s）"
                % (r["count"], len(body), "完整" if r["complete"] else "有残留"))
        elif cmd == 41921:
            r = bags.decode_lineup_response(body)
            add("- **阵容**：lineup_id=%s，%s 套"
                % (r.get("lineup_id"), r.get("count")))
    add("")

    # ---- 巅峰 BP ----
    # 用固定 body 长度过滤误切帧（45137=8 / 45139=12 / 45143=16 / 45144=32）
    BP_LEN = {45137: 8, 45139: 12, 45143: 16, 45144: 32}
    bp_events = [(ts, d, c, b) for ts, d, c, b, _h in events
                 if c in BP_LEN and len(b) == BP_LEN[c]]
    # 连续完全相同的帧去重（pktmon 慢回放/重传）
    dedup = []
    for e in bp_events:
        if dedup and dedup[-1][1:] == e[1:]:
            continue
        dedup.append(e)
    bp_events = dedup
    if bp_events:
        add("## 巅峰 BP 过程\n")
        other_pets = {}
        for _ts, d, cmd, body, _h in events:
            if d == "S" and cmd == 41635:
                r = bags.decode_other_pet_response(body)
                for p in r.get("pets", []):
                    other_pets[p["catchTime"]] = p
        for ts, d, cmd, body in bp_events:
            vals = [int.from_bytes(body[i * 4:i * 4 + 4], "big")
                    for i in range(len(body) // 4)]
            if cmd == 45137:
                add("- `45137 PEAK_JOIN` 报名，fightType=%s" % (vals[1] if len(vals) > 1 else "?"))
            elif cmd == 45139:
                add("- `45139 PEAK_MATCH` op=%s matchType=%s"
                    % (vals[0] if vals else "?", vals[1] if len(vals) > 1 else "?"))
            elif cmd == 45144:
                act = vals[0] if vals else -1
                mt = vals[1] if len(vals) > 1 else -1
                rival = vals[2] if len(vals) > 2 else -1
                if act == 1:
                    add("\n**我方提交：禁选（action=1）** matchType=%s 对手=%s" % (mt, rival))
                    add("")
                    add("| 序号 | catchTime | 精灵 | 等级 |")
                    add("|---|---|---|---|")
                    for i, cth in enumerate(vals[3:6]):
                        p = other_pets.get(cth)
                        add("| %d | %d | %s | %s |"
                            % (i + 1, cth, pet_name(p["id"]) if p else "?",
                               p["level"] if p else "?"))
                    add("")
                elif act == 2:
                    cth = vals[3] if len(vals) > 3 else 0
                    add("\n**我方提交：首发（action=2）** → catchTime=%d（%s）"
                        % (cth, my_pet_label(cth)))
                    add("")
                elif act == 3:
                    add("\n**我方提交：出战 5 只（action=3）**")
                    add("")
                    add("| 序号 | catchTime | 精灵 |")
                    add("|---|---|---|")
                    for i, cth in enumerate(vals[3:8]):
                        add("| %d | %d | %s |" % (i + 1, cth, my_pet_label(cth)))
                    add("")
            elif cmd == 45143:
                banned = vals[1:4]
                add("\n**对手禁掉我方**（`45143`，reserved=%s）：" % (vals[0] if vals else "?"))
                add("")
                add("| catchTime | 精灵 |")
                add("|---|---|")
                for cth in banned:
                    add("| %d | %s |" % (cth, my_pet_label(cth) if cth else "空"))
                add("")
    else:
        add("## 巅峰 BP 过程\n\n（本段没有巅峰 BP 相关命令）\n")

    # ---- 对手阵容 ----
    for _ts, d, cmd, body, _h in events:
        if d == "S" and cmd == 41635:
            r = bags.decode_other_pet_response(body)
            add("## 对手阵容（41635，%s）\n" % ("完整" if r.get("complete") else "有残留"))
            add("| catchTime | 精灵 | 等级 | HP | 背包 |")
            add("|---|---|---|---|---|")
            for p in r.get("pets", []):
                add("| %d | %s | %d | %d/%d | %s |"
                    % (p["catchTime"], pet_name(p["id"]), p["level"],
                       p["hp"], p["maxHp"], p["bag"]))
            add("")
            break

    # ---- 战斗 ----
    fight = [(ts, d, c, b) for ts, d, c, b, _h in events
             if c in (2405, 2407, 2406, 2505, 2506)]
    if fight:
        add("## 战斗过程\n")
        round_no = None
        for ts, d, cmd, body in fight:
            if d == "C" and cmd == 2405:
                sid = int.from_bytes(body[:4], "big") if len(body) >= 4 else 0
                add("- **我方选技能**：`%s`（%d）" % (skill_name(sid), sid))
            elif d == "C" and cmd == 2407:
                cth = int.from_bytes(body[:4], "big") if len(body) >= 4 else 0
                add("- **我方换精灵**：catchTime=%d" % cth)
            elif d == "C" and cmd == 2406:
                add("- **我方用道具**")
            elif d == "S" and cmd == 2407:
                try:
                    r = battle.decode_change_pet_info(body)
                    add("  - 场上换人：%s（catchTime=%d）HP %d/%d%s"
                        % (pet_name(r["petID"]), r["catchTime"], r["hp"], r["maxHp"],
                           "（阵亡上场）" if r["hp"] == 0 else ""))
                except Exception:  # noqa: BLE001
                    pass
            elif d == "S" and cmd == 2505:
                try:
                    r = battle.decode_use_skill_info(body)
                except Exception:  # noqa: BLE001
                    continue
                if r["round"] != round_no:
                    round_no = r["round"]
                    add("\n### 第 %s 回合\n" % round_no)
                for seg in r["segments"]:
                    tag = "先手" if seg.get("_role") == "first" else (
                        "后手" if seg.get("_role") == "second" else "追加")
                    side = "我方" if seg["userID"] == self_uid else "对方"
                    extra = []
                    if seg["atkTimes"] == 0:
                        extra.append("MISS")
                    if seg["isCrit"]:
                        extra.append("暴击")
                    if seg["effectName"]:
                        extra.append(seg["effectName"])
                    add("- %s %s 用 `%s`：伤害 %d（真伤 %d）剩余 HP %d/%d %s"
                        % (tag, side, skill_name(seg["skillID"]), seg["lostHP"],
                           seg["realHurtHp"], seg["remainHp"], seg["maxHpSelf"],
                           ("[" + "/".join(extra) + "]") if extra else ""))
            elif d == "S" and cmd == 2506:
                try:
                    r = battle.decode_fight_over(body)
                except Exception:  # noqa: BLE001
                    continue
                if not r.get("length_ok", True):
                    add("- `2506` 正文长度异常：%s" % r.get("error"))
                    continue
                won = battle.fight_over_winner(r, self_uid)
                verdict = {True: "**我方胜**", False: "**我方负**", None: "不判胜负"}[won]
                add("\n### 战斗结果\n")
                add("- `2506 FIGHT_OVER`：%s，winnerID=%d（%s），回合数 %d"
                    % (REASON_TEXT.get(r["reason"], "未知"), r["winnerID"],
                       "即本人" if r["winnerID"] == self_uid else "非本人", r["roundNum"]))
                add("- 判定：%s" % verdict)
        add("")
    else:
        add("## 战斗过程\n\n（本段没有战斗命令）\n")

    # ---- 未识别 ----
    unknown = Counter()
    for _ts, d, cmd, _b, _h in events:
        if cmd not in commands.BY_VALUE:
            unknown[(d, cmd)] += 1
    if unknown:
        add("## 未识别命令（CommandID 表里没有）\n")
        add("| 方向 | 命令 | 次数 |")
        add("|---|---|---|")
        for (d, cmd), n in unknown.most_common(15):
            add("| %s | `%d` | %d |" % (d, cmd, n))
        add("")

    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="抓包 → 可读回放报告")
    ap.add_argument("path")
    ap.add_argument("--port", type=int, default=1201)
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if not os.path.exists(args.path):
        print("找不到文件 %s" % args.path, file=sys.stderr)
        return 2
    if args.path.lower().endswith(".bin"):
        pieces = read_stream_file(args.path)
        has_ts = False
    else:
        pieces = read_pcapng(args.path, args.port)
        has_ts = True
    if not pieces:
        print("没有可解析的流（检查端口/文件）", file=sys.stderr)
        return 3
    events = frames_of(pieces)
    if not events:
        print("切不出帧", file=sys.stderr)
        return 4
    report = build(events, args.path, has_ts=has_ts)
    print(report)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(report)
        print("\n已写出 %s" % args.out, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
