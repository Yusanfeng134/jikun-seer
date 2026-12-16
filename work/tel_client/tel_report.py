# -*- coding: utf-8 -*-
"""统一埋点分析报告：读 session_*.jsonl，汇总成「客户端优化 + 脚本开发」可用的结论。

用法：
    python tel_report.py                    # 分析最新一个会话
    python tel_report.py --latest 5         # 最近 5 个会话逐个分析
    python tel_report.py --session peak     # 按文件名子串挑会话
    python tel_report.py --dir D:\\tel      # 自定义埋点目录（默认 SEER_TEL_DIR / C:\\pktcap\\telemetry）
    python tel_report.py --json             # 输出机器可读 JSON（便于后续统计/看板）
    python tel_report.py --list             # 只列出会话文件

报告内容：
    1. 会话概览          事件数 / 时长 / 文件
    2. 阶段耗时          登录 token / 网关 / 游戏服 / 密钥恢复 / 轮询 …… 成功失败 + 平均/最大 ms
    3. 网络命令          发送/接收命令直方图、S2C 响应延迟
    4. 密钥质量          off / known / decoded / rate / 耗时
    5. 轮询健康度        实际间隔 vs 目标间隔（p50/p95/max）、收包、首包时间、断线
    6. 异常与风险        失败原因、ERROR、疑似禁赛 banned_suspect
    7. 决策与状态        脚本决策条数（按 rule 聚合）、状态快照条数（脚本开发用）
    8. 结论与建议        自动给出优先优化项 / 风险提示
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

try:                                        # GBK 控制台下 emoji（如 ⚠）不可编码时降级
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:                           # noqa: BLE001
    pass

OUT_DIR = os.environ.get("SEER_TEL_DIR") or r"C:\pktcap\telemetry"

# 需要关注的阶段（按执行顺序展示）
STAGE_ORDER = ["token_refresh", "gateway", "gateway_handshake", "server_list",
               "game_connect", "game_login", "key_recovery", "poll", "battle",
               "match", "bp", "enter_peak"]


# ────────────────────────────── 读取 ──────────────────────────────

def latest_session_paths(directory=None, limit=1):
    """返回最新的 N 个 session_*.jsonl 路径（按修改时间倒序里的最早→最新）。"""
    directory = directory or OUT_DIR
    files = glob.glob(os.path.join(directory, "session_*.jsonl"))
    files.sort(key=lambda p: os.path.getmtime(p))
    if limit and len(files) > limit:
        files = files[-limit:]
    return files


def load_events(path):
    """逐行读 JSONL；坏行跳过。"""
    evs = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    evs.append(rec)
    except OSError:
        pass
    return evs


def load_sessions(paths):
    """返回 [(path, events), ...]。"""
    return [(p, load_events(p)) for p in paths]


# ────────────────────────────── 汇总 ──────────────────────────────

def _iter_stage_events(events):
    for e in events:
        stage = str(e.get("stage") or "")
        event = str(e.get("event") or "")
        if event in ("stage_ok", "stage_fail"):
            yield e


def summarize(events):
    """把事件列表汇总成结构化 dict。"""
    if not isinstance(events, list):
        events = []
    out = {
        "total_events": len(events),
        "session": "",
        "path": "",
        "duration_s": None,
        "stage_agg": {},
        "stages": [],
        "net_sent": {},
        "net_recv": {},
        "recv_latency_ms": [],
        "key": None,
        "poll": None,
        "polls": [],
        "guard": [],
        "failures": [],
        "errors": [],
        "rounds": [],
        "match": {},
        "decisions": 0,
        "decision_rules": {},
        "snapshots": 0,
        "event_counts": {},
    }
    for e in events:
        stage = str(e.get("stage") or "")
        event = str(e.get("event") or "")
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if not out["session"] and e.get("session"):
            out["session"] = str(e.get("session"))
        out["event_counts"]["%s.%s" % (stage, event)] = \
            out["event_counts"].get("%s.%s" % (stage, event), 0) + 1

        # 阶段
        if event in ("stage_ok", "stage_fail"):
            ms = data.get("duration_ms")
            agg = out["stage_agg"].setdefault(stage, {
                "count": 0, "ok": 0, "fail": 0, "durations": [], "error": ""})
            agg["count"] += 1
            if event == "stage_ok":
                agg["ok"] += 1
            else:
                agg["fail"] += 1
                agg["error"] = str(data.get("error") or "")[:200]
            if isinstance(ms, (int, float)):
                agg["durations"].append(float(ms))
            out["stages"].append({"stage": stage, "ok": event == "stage_ok",
                                  "duration_ms": ms, "error": agg["error"]})
        # 网络
        elif stage == "net" and event == "cmd_sent":
            cmd = data.get("cmd")
            out["net_sent"][str(cmd)] = out["net_sent"].get(str(cmd), 0) + 1
        elif stage == "net" and event == "cmd_recv":
            cmd = data.get("cmd")
            out["net_recv"][str(cmd)] = out["net_recv"].get(str(cmd), 0) + 1
            lat = data.get("latency_ms")
            if isinstance(lat, (int, float)) and lat >= 0:
                out["recv_latency_ms"].append(float(lat))
        # 密钥
        elif stage == "key" and event in ("recover", "recovered"):
            if event == "recover":
                out["key"] = dict(data)
        # 轮询
        elif stage == "poll" and event == "summary":
            out["polls"].append(dict(data))
        # 风险
        elif stage == "guard" and event == "banned_suspect":
            out["guard"].append(str(data.get("reason") or "?"))
        # 匹配 / 决策 / 状态
        elif stage == "match" and event == "start":
            out["match"]["start"] = dict(data)
        elif stage == "match" and event == "end":
            out["match"]["end"] = dict(data)
        elif stage == "script" and event == "decision":
            out["decisions"] += 1
            rule = str(data.get("rule") or "")
            out["decision_rules"][rule] = out["decision_rules"].get(rule, 0) + 1
        elif stage == "state" and event == "snapshot":
            out["snapshots"] += 1
        elif stage == "round" and event == "end":
            out["rounds"].append(dict(data))
        # 收尾 / 失败
        if event == "session_end":
            dur = data.get("duration_s")
            if isinstance(dur, (int, float)):
                out["duration_s"] = float(dur)
        if e.get("level") == "ERROR":
            out["errors"].append("%s.%s %s" % (
                stage, event,
                json.dumps(data, ensure_ascii=False)[:120] if data else ""))
        if event in ("fail", "stage_fail"):
            reason = data.get("reason") or data.get("error") or event
            out["failures"].append({"stage": stage, "reason": str(reason)[:200]})

    # 阶段聚合的均值/最大
    for agg in out["stage_agg"].values():
        ds = agg.pop("durations", [])
        agg["avg_ms"] = round(sum(ds) / len(ds), 1) if ds else None
        agg["max_ms"] = round(max(ds), 1) if ds else None

    # 轮询汇总（多轮取合计；抖动取最差值）
    if out["polls"]:
        p = out["polls"][-1]
        agg = {
            "rounds": len(out["polls"]),
            "seconds": round(sum(float(x.get("seconds") or 0) for x in out["polls"]), 2),
            "sent_45137": sum(int(x.get("sent_45137") or 0) for x in out["polls"]),
            "sent_45139": sum(int(x.get("sent_45139") or 0) for x in out["polls"]),
            "rx_bytes": sum(int(x.get("rx_bytes") or 0) for x in out["polls"]),
            "rx_frames": sum(int(x.get("rx_frames") or 0) for x in out["polls"]),
            "rx_cmds": {},
            "first_rx_s": p.get("first_rx_s"),
            "gap_p50_45137": p.get("gap_p50_45137"),
            "gap_p95_45137": p.get("gap_p95_45137"),
            "gap_max_45137": p.get("gap_max_45137"),
            "target_ms_45137": p.get("target_ms_45137"),
            "target_ms_45139": p.get("target_ms_45139"),
            "gap_p95_45139": p.get("gap_p95_45139"),
            "disconnect": p.get("disconnect"),
        }
        for x in out["polls"]:
            for k, v in (x.get("rx_cmds") or {}).items():
                agg["rx_cmds"][str(k)] = agg["rx_cmds"].get(str(k), 0) + int(v)
        out["poll"] = agg
    return out


def _fmt_ms(v):
    return "-" if v is None else ("%.0f" % v)


def _fmt(v):
    return "-" if v is None else str(v)


def _fmt_cmd_hist(hist, limit=8):
    if not hist:
        return "-"
    items = sorted(hist.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join("%s×%d" % (k, v) for k, v in items[:limit])


def render(summary, with_advice=True):
    """把 summarize() 的结果渲染成中文文本报告。"""
    s = summary or {}
    lines = []

    def add(fmt="", *args):
        lines.append(fmt % args if args else fmt)

    ev_total = s.get("total_events", 0)
    add("# 埋点报告：%s", s.get("session") or "(未知会话)")
    if s.get("path"):
        add("> 文件：%s", s.get("path"))
    add("> 事件数：%d，会话时长：%s s", ev_total, _fmt(s.get("duration_s")))
    add("")

    # 1. 阶段耗时
    stage_agg = s.get("stage_agg") or {}
    add("## 1. 阶段耗时（客户端优化核心）")
    add("| 阶段 | 次数 | 成功/失败 | 平均 ms | 最大 ms | 失败原因 |")
    add("|---|---|---|---|---|---|")
    if stage_agg:
        names = [n for n in STAGE_ORDER if n in stage_agg]
        names += [n for n in stage_agg if n not in names]
        for name in names:
            a = stage_agg[name]
            add("| %s | %d | %d/%d | %s | %s | %s |",
                name, a["count"], a["ok"], a["fail"],
                _fmt_ms(a.get("avg_ms")), _fmt_ms(a.get("max_ms")),
                a.get("error") or "-")
        total_ms = sum((a.get("avg_ms") or 0) for a in stage_agg.values())
        if total_ms:
            add("")
            add("阶段合计（平均）：%.0f ms；最慢阶段：**%s**",
                total_ms,
                max(stage_agg, key=lambda k: stage_agg[k].get("avg_ms") or 0))
    else:
        add("（无阶段埋点）")
    add("")

    # 2. 网络命令
    add("## 2. 网络命令（协议验证）")
    add("- 发送：%s", _fmt_cmd_hist(s.get("net_sent")))
    add("- 接收（解密后）：%s", _fmt_cmd_hist(s.get("net_recv")))
    lats = s.get("recv_latency_ms") or []
    if lats:
        add("- 响应延迟：平均 %.1f ms / 最大 %.1f ms（%d 条配对）",
            sum(lats) / len(lats), max(lats), len(lats))
    else:
        add("- 响应延迟：无配对数据（未解出/未配对）")
    if s.get("net_recv") and s.get("key"):
        add("- 注：S2C 命令为 best-effort 解码（22B 帧；密钥第 4/5 字节在 18B 帧上不可验证，"
            "cmd 可能被翻转，必要时用事件里的 pt_hex 复核）")
    add("")

    # 3. 密钥
    key = s.get("key") or {}
    add("## 3. 密钥恢复质量")
    if key:
        add("- off=%s，已知 %s/10 字节，解码命中率 %s（%s/%s），耗时 %s ms",
            _fmt(key.get("off")), _fmt(key.get("known_bytes")),
            _fmt(key.get("rate")), _fmt(key.get("decoded")), _fmt(key.get("total")),
            _fmt_ms(key.get("elapsed_ms")))
    else:
        add("（无密钥埋点）")
    add("")

    # 4. 轮询健康度
    poll = s.get("poll") or {}
    add("## 4. 轮询健康度（匹配速度直接指标）")
    if poll:
        add("- 窗口：%s s（%s 轮），首包：%s s，断线：%s",
            _fmt(poll.get("seconds")), _fmt(poll.get("rounds")),
            _fmt(poll.get("first_rx_s")), poll.get("disconnect") or "无")
        add("- 发送：45137×%s（目标 %s ms）、45139×%s（目标 %s ms）",
            _fmt(poll.get("sent_45137")), _fmt(poll.get("target_ms_45137")),
            _fmt(poll.get("sent_45139")), _fmt(poll.get("target_ms_45139")))
        add("- 45137 实际间隔：p50=%s / p95=%s / max=%s ms",
            _fmt(poll.get("gap_p50_45137")), _fmt(poll.get("gap_p95_45137")),
            _fmt(poll.get("gap_max_45137")))
        add("- 45139 实际间隔：p95=%s ms", _fmt(poll.get("gap_p95_45139")))
        add("- 收包：%s 字节 / %s 帧；S2C 命令：%s",
            _fmt(poll.get("rx_bytes")), _fmt(poll.get("rx_frames")),
            _fmt_cmd_hist(poll.get("rx_cmds")))
    else:
        add("（无轮询埋点）")
    add("")

    # 5. 异常与风险
    add("## 5. 异常与风险")
    fails = s.get("failures") or []
    errs = s.get("errors") or []
    guard = s.get("guard") or []
    if fails:
        add("- 失败原因（%d 条）：", len(fails))
        seen = {}
        for f in fails:
            k = "%s: %s" % (f.get("stage"), f.get("reason"))
            seen[k] = seen.get(k, 0) + 1
        for k, v in sorted(seen.items(), key=lambda kv: -kv[1])[:8]:
            add("  - %s ×%d", k, v)
    if errs:
        add("- ERROR（%d 条）示例：%s", len(errs), errs[-1])
    if guard:
        add("- ⚠ 疑似禁赛/被限制事件 %d 条：%s", len(guard), ", ".join(guard[-5:]))
    if not (fails or errs or guard):
        add("- 无异常事件")
    add("")

    # 6. 决策与状态（脚本开发）
    add("## 6. 决策与状态（脚本开发）")
    add("- 决策埋点：%d 条；按规则：%s",
        int(s.get("decisions") or 0), _fmt_cmd_hist(s.get("decision_rules")))
    add("- 状态快照：%d 条", int(s.get("snapshots") or 0))
    match = s.get("match") or {}
    if match.get("start") or match.get("end"):
        add("- 对局：%s → %s",
            json.dumps(match.get("start") or {}, ensure_ascii=False),
            json.dumps(match.get("end") or {}, ensure_ascii=False))
    add("")

    # 7. 结论与建议
    if with_advice:
        add("## 7. 结论与建议")
        advice = build_advice(s)
        for i, a in enumerate(advice, 1):
            add("%d. %s", i, a)
        add("")

    return "\n".join(lines)


def build_advice(s):
    """根据汇总给出优化/风险建议。"""
    advice = []
    stage_agg = s.get("stage_agg") or {}
    key = s.get("key") or {}
    poll = s.get("poll") or {}
    guard = s.get("guard") or []
    fails = s.get("failures") or []

    # 密钥恢复耗时
    key_agg = stage_agg.get("key_recovery") or {}
    if (key_agg.get("avg_ms") or 0) >= 2500:
        advice.append("密钥恢复平均 %.0f ms，是客户端主耗时项 —— 优先优化（缓存/增量恢复/缩短 "
                      "init 帧收集窗口；目标 <2s）。" % key_agg["avg_ms"])
    if isinstance(key.get("rate"), (int, float)) and key["rate"] < 0.9:
        advice.append("密钥解码命中率 %.1f%% < 90%%，恢复模型可能不稳，先复核 off/key "
                      "（换会话交叉验证）。" % (key["rate"] * 100))
    # token
    token_agg = stage_agg.get("token_refresh") or {}
    if (token_agg.get("avg_ms") or 0) >= 1500:
        advice.append("token 刷新平均 %.0f ms 偏慢（网络/风控可能），建议复用 token 缓存、"
                      "避免频繁刷新。" % token_agg["avg_ms"])

    # 轮询抖动
    target = poll.get("target_ms_45137") or 185.0
    p95 = poll.get("gap_p95_45137")
    if isinstance(p95, (int, float)):
        ratio = p95 / target
        if ratio > 1.3:
            advice.append("45137 轮询 p95 间隔 %.0f ms（目标 %.0f ms，超出 %.0f%%）——发送循环"
                          "被阻塞（recv/解析/GIL），建议把发送与接收解耦或预构造帧。"
                          % (p95, target, (ratio - 1) * 100))
        elif ratio <= 1.1:
            advice.append("45137 轮询节奏达标（p95 %.0f ms ≈ 目标 %.0f ms）。" % (p95, target))
    if isinstance(poll.get("first_rx_s"), (int, float)):
        if poll["first_rx_s"] > 3:
            advice.append("首包到达 %.2fs 偏慢，检查 45137/45139 发送时机与登录后等待时间。"
                          % poll["first_rx_s"])
    # 禁赛/无回执
    if guard:
        advice.append("检测到疑似禁赛/被限制（%s）：立即停止该账号轮询，换号并降低频率；"
                      "证据已写入 guard.banned_suspect。" % ", ".join(guard[-3:]))
    elif poll and int(poll.get("rx_bytes") or 0) == 0 and \
            float(poll.get("seconds") or 0) >= 8:
        advice.append("轮询窗口内零回执：账号可能被限制或 45137/45139 帧不合法（对照抓包逐字节比对）。")

    # 失败原因
    if fails:
        reasons = [f.get("reason") or "" for f in fails if "token_refresh_fail" in str(f.get("reason"))]
        if reasons:
            advice.append("token 刷新失败：refresh_token 可能已被轮换消费，按恢复手册重新抓取。")
    # 决策
    if int(s.get("decisions") or 0) > 0:
        advice.append("已记录 %d 条脚本决策（按 rule 聚合），可直接做脚本复盘/回归对比。"
                      % int(s["decisions"]))
    if not advice:
        advice.append("本会话未见明显异常；数据不足时可开启 SEER_TEL_LEVEL=DEBUG 获取轮询 tick 明细。")
    return advice


# ────────────────────────────── CLI ──────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(description="统一埋点分析报告（session_*.jsonl）")
    ap.add_argument("--dir", default=None, help="埋点目录（默认 %s）" % OUT_DIR)
    ap.add_argument("--session", default=None, help="按文件名子串筛选会话")
    ap.add_argument("--latest", type=int, default=1, help="分析最近 N 个会话（默认 1）")
    ap.add_argument("--all", action="store_true", help="分析目录下全部会话")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--list", action="store_true", help="只列出会话文件")
    args = ap.parse_args(argv)

    directory = args.dir or OUT_DIR
    paths = sorted(glob.glob(os.path.join(directory, "session_*.jsonl")),
                   key=lambda p: os.path.getmtime(p))
    if args.session:
        paths = [p for p in paths if args.session in os.path.basename(p)]
    if not paths:
        print("未找到埋点文件：%s（session_*.jsonl）" % directory)
        return 2
    if args.list:
        for p in paths:
            print("%s  %8d B  %s" % (
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p))),
                os.path.getsize(p), p))
        return 0
    if not args.all and not args.session:
        paths = paths[-max(1, args.latest):]

    results = []
    for p in paths:
        evs = load_events(p)
        s = summarize(evs)
        s["path"] = p
        results.append(s)
        if not args.json:
            print(render(s))
            print("=" * 78)
            print("")
    if args.json:
        print(json.dumps(results[0] if len(results) == 1 else results,
                         ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
