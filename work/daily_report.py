# -*- coding: utf-8 -*-
"""每日战报生成：读取 match_stats.jsonl，输出 Markdown 战报。

用法：
    python daily_report.py                 # 今天
    python daily_report.py --date 2026-12-01
    python daily_report.py --all           # 全部日期汇总
    python daily_report.py --days 7        # 最近 7 天趋势 + 今日战报
"""
import argparse
import json
import os
import statistics
import time
from collections import Counter, defaultdict

WORK = r"E:\seer研究室\work"
STATS = os.path.join(WORK, "match_stats.jsonl")
OUTDIR = os.path.join(WORK, "战报")

REASON_NAMES = {
    "settlement": "正常结算",
    "no_battle_start": "对手未开战",
    "safe_surrender": "安全认输",
    "match_rejected": "匹配被拒",
    "match_timeout": "匹配超时",
    "disconnect": "断线",
    "battle_timeout": "战斗超时",
    "switch_denied_surrender": "换宠被拒认输",
    "bad_match": "对手信息无效",
    "user_stop": "用户停止",
    "unknown": "未知",
}


def load_records():
    recs = []
    try:
        with open(STATS, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if isinstance(r, dict):
                    recs.append(r)
    except OSError:
        pass
    return recs


def fmt_num(v, nd=2):
    if isinstance(v, (int, float)):
        return ("%." + str(nd) + "f") % v
    return "--"


def summarize(recs):
    n = len(recs)
    wins = sum(1 for r in recs if r.get("won") is True)
    losses = sum(1 for r in recs if r.get("won") is False)
    unknown = n - wins - losses
    rounds = [r["rounds"] for r in recs if isinstance(r.get("rounds"), (int, float))]
    matchs = [r["match_s"] for r in recs if isinstance(r.get("match_s"), (int, float))]
    enters = [r["enter_s"] for r in recs if isinstance(r.get("enter_s"), (int, float))]
    battles = [r["battle_s"] for r in recs if isinstance(r.get("battle_s"), (int, float))]
    reasons = Counter(str(r.get("end_reason") or "unknown") for r in recs)
    return {
        "n": n, "wins": wins, "losses": losses, "unknown": unknown,
        "winrate": (100.0 * wins / n) if n else 0.0,
        "rounds": rounds, "matchs": matchs, "enters": enters, "battles": battles,
        "reasons": reasons,
    }


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(x) for x in row) + " |")
    return "\n".join(out)


def build_report(date_str, recs, days_trend):
    day = [r for r in recs if str(r.get("ts") or "").startswith(date_str)]
    md = ["# 赛尔号巅峰战报 — %s" % date_str, ""]
    if not day:
        md.append("> 当日无对局记录。")
        return "\n".join(md) + "\n"
    md.append("## 总览")
    s = summarize(day)
    md.append(md_table(
        ["局数", "胜", "负", "无结果", "胜率", "平均回合", "平均匹配", "平均战斗"],
        [[s["n"], s["wins"], s["losses"], s["unknown"],
          "%.1f%%" % s["winrate"],
          fmt_num(statistics.mean(s["rounds"]) if s["rounds"] else None, 1),
          fmt_num(statistics.mean(s["matchs"]) if s["matchs"] else None, 2) + "s",
          fmt_num(statistics.mean(s["battles"]) if s["battles"] else None, 1) + "s"]]))
    md.append("")
    md.append("## 按账号 × 模式")
    rows = []
    groups = defaultdict(list)
    for r in day:
        groups[(str(r.get("uid")), r.get("mode"))].append(r)
    for (uid, mode), grp in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        g = summarize(grp)
        name = "3v3" if str(mode) == "1" else ("6v6" if str(mode) == "2" else str(mode))
        rows.append([uid, name, g["n"], g["wins"], g["losses"],
                     "%.1f%%" % g["winrate"],
                     fmt_num(statistics.mean(g["rounds"]) if g["rounds"] else None, 1),
                     fmt_num(statistics.mean(g["matchs"]) if g["matchs"] else None, 2) + "s"])
    md.append(md_table(["账号", "模式", "局数", "胜", "负", "胜率", "平均回合", "平均匹配"], rows))
    md.append("")
    md.append("## 结束原因")
    reason_rows = [[REASON_NAMES.get(k, k), v] for k, v in s["reasons"].most_common()]
    md.append(md_table(["原因", "次数"], reason_rows))
    md.append("")
    if days_trend:
        md.append("## 近 %d 天趋势" % len(days_trend))
        trows = []
        for d, ds in days_trend:
            trows.append([d, ds["n"], ds["wins"], ds["losses"], "%.1f%%" % ds["winrate"]])
        md.append(md_table(["日期", "局数", "胜", "负", "胜率"], trows))
        md.append("")
    md.append("## 对局明细")
    detail = []
    for r in sorted(day, key=lambda x: str(x.get("ts") or "")):
        won = r.get("won")
        res = "胜" if won is True else ("负" if won is False else "?")
        detail.append([
            str(r.get("ts") or "")[11:19],
            "3v3" if str(r.get("mode")) == "1" else ("6v6" if str(r.get("mode")) == "2" else str(r.get("mode"))),
            r.get("rounds", "--"), res,
            fmt_num(r.get("match_s"), 2) + "s",
            fmt_num(r.get("battle_s"), 1) + "s",
            REASON_NAMES.get(str(r.get("end_reason") or "unknown"),
                             str(r.get("end_reason") or "unknown")),
        ])
    md.append(md_table(["时间", "模式", "回合", "结果", "匹配", "战斗", "结束原因"], detail))
    md.append("")
    md.append("---")
    md.append("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    return "\n".join(md) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out", default=OUTDIR)
    args = ap.parse_args()
    recs = load_records()
    if not recs:
        print("没有对局记录")
        return 1
    dates = sorted({str(r.get("ts") or "")[:10] for r in recs if r.get("ts")})
    os.makedirs(args.out, exist_ok=True)
    if args.all:
        targets = dates[-args.days:]
    else:
        targets = [args.date or time.strftime("%Y-%m-%d")]
    made = []
    for d in targets:
        recent = [time.strftime("%Y-%m-%d", time.localtime(time.time() - d * 86400))
                  for d in range(args.days - 1, -1, -1)]
        trend = []
        for dd in recent:
            day = [r for r in recs if str(r.get("ts") or "").startswith(dd)]
            trend.append((dd, summarize(day)))
        md = build_report(d, recs, trend)
        path = os.path.join(args.out, "战报-%s.md" % d)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(md)
        made.append(path)
        day = [r for r in recs if str(r.get("ts") or "").startswith(d)]
        s = summarize(day)
        print("%s：%d 局 %d 胜 %.1f%% → %s"
              % (d, s["n"], s["wins"], s["winrate"], path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
