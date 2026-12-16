# -*- coding: utf-8 -*-
"""战报复盘工具：解析 session 日志，输出每局指标与败局问题清单。

用法:
  python battle_review.py [日志文件...] [--out 输出md]
  SeerPeakClient.exe --mode review   （打包版，GUI「战报复盘」按钮调用）

指标:
  - 局数/胜负/回合/结束原因
  - 技能无效次数 / 换宠次数 / 属性技能使用次数
  - 平均技能克制效率 / 低效回合数（<0.75 倍率）
"""
import os
import re
import sys

try:
    import client_paths as CP
    WORK = CP.WORK
except Exception:  # noqa: BLE001
    CP = None
    WORK = os.path.dirname(os.path.abspath(__file__))
for _p in (WORK, r"E:\seer研究室\work", r"C:\pktcap", r"C:\pktcap\client"):
    try:
        if _p and os.path.isdir(_p):
            sys.path.insert(0, _p)
    except Exception:  # noqa: BLE001
        pass

import battle_policy as BP  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

_TS = re.compile(r"^\[(\d\d:\d\d:\d\d)\]\s*(?:\[U(\d+)\]\s*)?(.*)$")


def log_dirs():
    out = [os.path.join(WORK, "logs")]
    try:
        out.append(os.path.join(WORK, "userdata", "logs"))
    except Exception:  # noqa: BLE001
        pass
    return out


def log_files_default():
    out = []
    for d in log_dirs():
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if fn.startswith("session_") and fn.endswith(".log"):
                    out.append(os.path.join(d, fn))
    return out


class Battle:
    def __init__(self, uid, start_ts):
        self.uid = uid
        self.start = start_ts
        self.end = None
        self.opp = None
        self.result = None
        self.opp_pets = {}
        self.turns = 0
        self.invalid = 0
        self.switches = 0
        self.utility_skills = 0
        self.effs = []
        self.low_eff_turns = 0
        self.deaths = 0

    def summary(self):
        won = None
        reason = None
        rounds = self.turns
        if self.result:
            won = self.result.get("won")
            reason = self.result.get("reason")
            rounds = self.result.get("roundNum") or rounds
        avg_eff = (sum(self.effs) / len(self.effs)) if self.effs else 0.0
        return {
            "uid": self.uid, "start": self.start, "end": self.end,
            "opp": self.opp, "won": won, "reason": reason, "rounds": rounds,
            "turns": self.turns, "invalid": self.invalid,
            "switches": self.switches, "utility": self.utility_skills,
            "avg_eff": round(avg_eff, 2), "low_eff": self.low_eff_turns,
            "deaths": self.deaths,
        }


def parse_logs(files):
    pol = BP.get_policy()
    my_pets_cache = {}

    def my_pets(uid):
        if uid in my_pets_cache:
            return my_pets_cache[uid]
        try:
            _e, pets = parse_pet_segments(
                open(os.path.join(WORK, "init_%s.bin" % uid), "rb").read())
        except (OSError, ValueError, TypeError):
            pets = []
        my_pets_cache[uid] = {q["catchTime"]: q for q in pets}
        return my_pets_cache[uid]

    battles = []
    cur = {}
    cur_uid = None
    for fp in files:
        try:
            lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for raw in lines:
            m = _TS.match(raw.strip())
            if not m:
                continue
            ts, uid_s, rest = m.groups()
            um = re.search(r"uid=(\d+)", rest)
            if um:
                cur_uid = um.group(1)
            uid = uid_s or cur_uid
            if not uid:
                continue
            if "匹配成功" in rest:
                b = Battle(uid, ts)
                om = re.search(r"opp=([0-9A-F]{8})", rest)
                if om:
                    b.opp = om.group(1)
                cur[uid] = b
                battles.append(b)
                continue
            b = cur.get(uid)
            if b is None:
                continue
            om = re.search(r"对手宠物 \d+: \[(.*?)\]", rest)
            if om:
                for ct_s, sp_s in re.findall(
                        r"([0-9A-F]{8})\(种([0-9A-F]{4})\)", om.group(1)):
                    b.opp_pets[int(ct_s, 16)] = int(sp_s, 16)
                continue
            if "🏁 战斗结束" in rest:
                rm = re.search(r"result=\{(.*?)\}", rest)
                if rm:
                    try:
                        b.result = eval("{" + rm.group(1) + "}",
                                        {"true": True, "false": False})
                    except Exception:              # noqa: BLE001
                        b.result = None
                b.end = ts
                cur[uid] = None
                continue
            if "→ C2S 2405 skill=" in rest:
                b.turns += 1
                sm = re.search(r"skill=([0-9A-F]+)", rest)
                if sm:
                    sid = int(sm.group(1), 16)
                    mv = pol.moves.get(sid) or {}
                    if (mv.get("power") or 0) <= 0:
                        b.utility_skills += 1
                    else:
                        ob = list(b.opp_pets.items())
                        if ob:
                            oattr = pol.attr_of(ob[-1][1])
                            f = pol.factor(mv.get("type_name") or "", oattr)
                            b.effs.append(f)
                            if f < 0.75:
                                b.low_eff_turns += 1
                continue
            if "服务端判定技能" in rest and "无效" in rest:
                b.invalid += 1
            elif "λ 换宠 → C2S 2407" in rest:
                b.switches += 1
            elif "阵亡" in rest:
                b.deaths += 1
    return battles


def build_report(files=None):
    """返回 (markdown文本, 行摘要列表)。"""
    files = files or log_files_default()
    if not files:
        return "未找到日志文件（logs/session_*.log）", []
    battles = [b for b in parse_logs(files) if b.result or b.turns]
    rows = [b.summary() for b in battles]
    wins = [r for r in rows if r["won"]]
    losses = [r for r in rows if r["won"] is False]
    md = ["# 战报复盘（%s）" % ", ".join(os.path.basename(f) for f in files),
          "", "## 汇总", "",
          "| 结果 | 局数 | 平均回合 | 平均克制 | 低效回合 | 无效技能 | 属性技 | 换宠 |",
          "|---|---|---|---|---|---|---|---|"]
    for label, group in (("胜", wins), ("负", losses)):
        if not group:
            continue
        md.append("| %s | %d | %.1f | %.2f | %d | %d | %d | %d |" % (
            label, len(group),
            sum(r["rounds"] for r in group) / len(group),
            sum(r["avg_eff"] for r in group) / len(group),
            sum(r["low_eff"] for r in group),
            sum(r["invalid"] for r in group),
            sum(r["utility"] for r in group),
            sum(r["switches"] for r in group)))
    if not rows:
        md += ["", "（未解析到对局记录）"]
    md += ["", "## 每局明细", ""]
    for r in rows:
        md.append("- %s U%s opp=%s 回合=%s 结果=%s 无效=%d 换宠=%d 属性技=%d "
                  "平均克制=%.2f 低效回合=%d"
                  % (r["start"], r["uid"] or "?", r["opp"] or "-", r["rounds"],
                     "胜" if r["won"] else ("负" if r["won"] is False else "?"),
                     r["invalid"], r["switches"], r["utility"],
                     r["avg_eff"], r["low_eff"]))
    return "\n".join(md), rows


def main():
    argv = sys.argv[1:]
    files = [a for a in argv if not a.startswith("--")]
    out_arg = None
    if "--out" in argv:
        i = argv.index("--out")
        if i + 1 < len(argv):
            out_arg = argv[i + 1]
    text, rows = build_report(files or None)
    print(text)
    if not rows:
        return 0
    out = out_arg or os.path.join(WORK, "战报",
                                  "复盘_%s.md" % os.path.basename(
                                      (files or log_files_default())[-1]
                                  ).replace("session_", "").replace(".log", ""))
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "w", encoding="utf-8").write(text)
        print("\n已保存:", out)
    except OSError as e:  # noqa: BLE001
        print("保存失败:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
