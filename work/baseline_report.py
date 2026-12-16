# -*- coding: utf-8 -*-
"""生成历史对局基线报表（Markdown），用于后续对比 BP/策略修复效果。

输出：E:\\seer研究室\\work\\对局基线报表-2026-11-30.md
"""
import glob
import json
import os
import re
import time
from collections import Counter, defaultdict

WORK = r"E:\seer研究室\work"
STATS = os.path.join(WORK, "match_stats.jsonl")
OUT = os.path.join(WORK, "对局基线报表-2026-11-30.md")

ANOM_PATTERNS = {
    "empty_ack(空回执)": re.compile(r"空回执"),
    "timeout_reason2(操作超时)": re.compile(r"reason': 2"),
    "early_surrender(主动认输)": re.compile(r"主动认输"),
    "recover(恢复出招)": re.compile(r"恢复出招"),
    "server_kill(服务端阵亡)": re.compile(r"阵亡（服务端确认）"),
    "invalid_skill(无效技能)": re.compile(r"服务端判定技能"),
}


def load_stats():
    rows = []
    if not os.path.exists(STATS):
        return rows
    with open(STATS, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                pass
    return rows


def scan_logs():
    per_file = {}
    files = []
    for pat in ("test_916_*.txt", "test_918_*.txt", "auto_validate_batch_*.txt",
                "peak_watch_batch_*.txt"):
        files.extend(glob.glob(os.path.join(WORK, pat)))
    for path in sorted(set(files)):
        counts = Counter()
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    for name, pat in ANOM_PATTERNS.items():
                        if pat.search(ln):
                            counts[name] += 1
        except OSError:
            continue
        if counts:
            per_file[os.path.basename(path)] = counts
    return per_file


def main():
    rows = load_stats()
    by_date = defaultdict(list)
    for r in rows:
        ts = str(r.get("ts", ""))
        by_date[ts[:10]].append(r)

    lines = []
    lines.append("# 对局基线报表（自动生成）")
    lines.append("")
    lines.append("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("")
    lines.append("## 一、按日期 / 账号 / 模式统计")
    lines.append("")
    lines.append("| 日期 | 账号 | 模式 | 局数 | 胜 | 平均回合 | 平均战斗s | 平均进巅峰s | 平均匹配s |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for date in sorted(by_date):
        group = defaultdict(list)
        for r in by_date[date]:
            group[(str(r.get("uid")), r.get("mode"))].append(r)
        for (uid, mode), recs in sorted(group.items()):
            rs = [x.get("rounds") or 0 for x in recs]
            bs = [x.get("battle_s") or 0 for x in recs]
            es = [x.get("enter_s") or 0 for x in recs if x.get("enter_s")]
            ms = [x.get("match_s") or 0 for x in recs if x.get("match_s")]
            lines.append("| %s | %s | %s | %d | %d | %.1f | %.1f | %.2f | %.2f |"
                         % (date, uid, "3v3" if mode == 1 else "6v6", len(recs),
                            sum(1 for x in recs if x.get("won") is True),
                            sum(rs) / len(rs), sum(bs) / len(bs),
                            (sum(es) / len(es)) if es else 0.0,
                            (sum(ms) / len(ms)) if ms else 0.0))
    lines.append("")
    lines.append("## 二、异常事件统计（扫描历史日志）")
    lines.append("")
    lines.append("| 日志文件 | " + " | ".join(ANOM_PATTERNS.keys()) + " |")
    lines.append("|---" * (len(ANOM_PATTERNS) + 1) + "|")
    per_file = scan_logs()
    for name in sorted(per_file):
        c = per_file[name]
        lines.append("| %s | %s |" % (name, " | ".join(str(c[k]) for k in ANOM_PATTERNS)))
    lines.append("")
    lines.append("## 三、说明")
    lines.append("")
    lines.append("- 空回执：2407 换宠被服务器拒绝；操作超时(reason=2)：服务器判我方操作超时；")
    lines.append("- 本报表用于对比后续修复（BP 45143 语义、2505 权威解析、换宠逻辑）的效果。")
    lines.append("")

    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("报表已生成:", OUT, "(%d 字节)" % os.path.getsize(OUT))
    print("日期组:", {d: len(v) for d, v in sorted(by_date.items())})
    print("异常日志文件数:", len(per_file))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
