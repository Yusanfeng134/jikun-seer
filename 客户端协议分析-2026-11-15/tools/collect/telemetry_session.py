# -*- coding: utf-8 -*-
"""管理后台埋点模块：读客户端统一埋点 ``session_*.jsonl``，提供会话聚合/明细/实时/导出。

数据源（与客户端 `C:\\pktcap\\client\\telemetry.py` v2 一致）：
    C:\\pktcap\\telemetry\\session_<YYYYMMDD_HHMMSS>_<会话名>_<pid>.jsonl
    一行一个事件：{ts, session, stage, event, level, data}
    可用环境变量 SEER_TEL_DIR 覆盖目录（离线自检 / 打包环境重定向）。

供 dashboard.py 调用：
    load_sessions(limit=200)     会话结构化记录
    summary(limit=500)           后台「埋点分析」页汇总
    sessions(limit=100)          会话列表行（表格用）
    session_detail(file, limit)  单会话事件明细（拒绝路径穿越）
    live(age_s=300)              运行中/最近会话
    export_csv()                 会话级 CSV（带 BOM）

设计要点：
    - 只读、绝不抛到调用方（dashboard 路由再兜一层）；坏行跳过；
    - 按 (mtime, size) 缓存解析结果，10 秒轮询不重复解析大文件；
    - 事件 → 会话记录的归一化在 _parse_session 里一次完成（stage/key/poll/net/guard/match/决策…）。
"""
from __future__ import annotations

import csv
import glob
import io
import json
import os
import time

import paths

#: 埋点目录（与客户端 telemetry.py 的 OUT_DIR 相同；可用 SEER_TEL_DIR 覆盖）
DIR = os.environ.get("SEER_TEL_DIR") or os.path.join(paths.PKTCAP, "telemetry")

#: 阶段展示顺序（客户端里出现过的阶段）
STAGE_ORDER = ["token_refresh", "gateway", "game_connect", "game_login",
               "key_recovery", "poll", "peak.enter", "match.search", "match",
               "bp.bp", "battle.battle", "login.token", "login.gateway",
               "login.game_login"]

#: 解析缓存：path -> (mtime, size, record)
_CACHE = {}

_MAX_ERRORS = 20


# ────────────────────────── 基础工具 ──────────────────────────

def _client_of(name: str, session_id: str = "") -> str:
    """从会话名/session_id 判断客户端类型。"""
    s = ("%s %s" % (name or "", session_id or "")).lower()
    if "flash" in s:
        return "flash_bot"
    if "peak" in s or "poll" in s:
        return "peak_poll"
    return "other"


def _fmt_time(epoch) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(epoch)))
    except (TypeError, ValueError, OSError):
        return "-"


def _pct(vals, q):
    """百分位数（线性插值）；空列表返回 None。"""
    if not vals:
        return None
    s = sorted(float(v) for v in vals)
    if len(s) == 1:
        return round(s[0], 1)
    k = (len(s) - 1) * (q / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def _load_events(path):
    """逐行读 JSONL；坏行跳过。返回 (events, bad_lines)。"""
    events = []
    bad = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if isinstance(rec, dict):
                    events.append(rec)
                else:
                    bad += 1
    except OSError:
        return [], 0
    return events, bad


def _session_files():
    return glob.glob(os.path.join(DIR, "session_*.jsonl"))


# ────────────────────────── 单会话解析 ──────────────────────────

def _parse_session(path):
    """把一个 session JSONL 解析成结构化会话记录（含聚合）。"""
    events, bad = _load_events(path)
    try:
        st = os.stat(path)
        mtime, size = st.st_mtime, st.st_size
    except OSError:
        mtime, size = 0.0, 0

    rec = {
        "file": os.path.basename(path),
        "path": path,
        "session_id": os.path.splitext(os.path.basename(path))[0],
        "name": "",
        "client": "other",
        "pid": None,
        "started": mtime,
        "started_str": _fmt_time(mtime),
        "mtime": mtime,
        "size": size,
        "duration_s": None,
        "events": len(events),
        "bad_lines": bad,
        "ended": False,
        "errors": 0,
        "error_samples": [],
        "failures": [],
        "stages": {},
        "key": None,
        "poll": None,
        "net_sent": {},
        "net_recv": {},
        "guards": [],
        "match": None,
        "decisions": 0,
        "decision_rules": {},
        "snapshots": 0,
        "rounds": [],
        "last": None,
        "live_ts": None,
    }
    stage_raw = {}
    poll_acc = None
    for e in events:
        stage = str(e.get("stage") or "")
        event = str(e.get("event") or "")
        level = str(e.get("level") or "")
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        ts = e.get("ts")
        if e.get("session") and rec["name"] == "":
            sid = str(e.get("session"))
            rec["session_id"] = sid
        rec["last"] = {"ts": ts, "stage": stage, "event": event, "level": level}

        # 会话生命周期
        if stage == "sys" and event == "session_start":
            rec["name"] = str(data.get("session") or "")
            rec["pid"] = data.get("pid")
            rec["client"] = _client_of(rec["name"], rec["session_id"])
        elif stage == "sys" and event == "session_end":
            rec["ended"] = True
            try:
                rec["duration_s"] = round(float(data.get("duration_s")), 2)
            except (TypeError, ValueError):
                pass

        # 阶段
        if event in ("stage_ok", "stage_fail"):
            agg = stage_raw.setdefault(stage, {"count": 0, "ok": 0, "fail": 0,
                                               "durations": [], "error": ""})
            agg["count"] += 1
            if event == "stage_ok":
                agg["ok"] += 1
            else:
                agg["fail"] += 1
                err = str(data.get("error") or "")
                if err:
                    agg["error"] = err[:160]
                    if len(rec["failures"]) < _MAX_ERRORS:
                        rec["failures"].append({"stage": stage, "reason": err[:200]})
            d = data.get("duration_ms")
            if isinstance(d, (int, float)):
                agg["durations"].append(float(d))
        # 网络
        elif stage == "net" and event == "cmd_sent":
            cmd = str(data.get("cmd"))
            rec["net_sent"][cmd] = rec["net_sent"].get(cmd, 0) + 1
        elif stage == "net" and event == "cmd_recv":
            cmd = str(data.get("cmd"))
            rec["net_recv"][cmd] = rec["net_recv"].get(cmd, 0) + 1
        # 密钥
        elif stage == "key" and event == "recover":
            rec["key"] = {
                "off": data.get("off"),
                "known": data.get("known_bytes"),
                "decoded": data.get("decoded"),
                "total": data.get("total"),
                "rate": data.get("rate"),
                "elapsed_ms": data.get("elapsed_ms"),
            }
        # 轮询（一个会话可能有多轮 summary，这里合并）
        elif stage == "poll" and event == "summary":
            if poll_acc is None:
                poll_acc = {"rounds": 0, "seconds": 0.0, "sent_45137": 0,
                            "sent_45139": 0, "rx_bytes": 0, "rx_frames": 0,
                            "_p95": [], "_gap_max": None, "disconnects": 0,
                            "first_rx_s": None, "target_ms_45137": None,
                            "rx_cmds": {}, "disconnect": ""}
            poll_acc["rounds"] += 1
            for fld in ("seconds", "sent_45137", "sent_45139",
                        "rx_bytes", "rx_frames"):
                v = data.get(fld)
                if isinstance(v, (int, float)):
                    poll_acc[fld] += float(v)
            if isinstance(data.get("gap_p95_45137"), (int, float)):
                poll_acc["_p95"].append(float(data["gap_p95_45137"]))
            if isinstance(data.get("gap_max_45137"), (int, float)):
                poll_acc["_gap_max"] = (float(data["gap_max_45137"])
                                        if poll_acc["_gap_max"] is None
                                        else max(poll_acc["_gap_max"],
                                                 float(data["gap_max_45137"])))
            if data.get("disconnect"):
                poll_acc["disconnects"] += 1
                poll_acc["disconnect"] = str(data.get("disconnect"))
            if poll_acc["first_rx_s"] is None and data.get("first_rx_s") is not None:
                poll_acc["first_rx_s"] = data.get("first_rx_s")
            if data.get("target_ms_45137") is not None:
                poll_acc["target_ms_45137"] = data.get("target_ms_45137")
            for k, v in (data.get("rx_cmds") or {}).items():
                poll_acc["rx_cmds"][str(k)] = poll_acc["rx_cmds"].get(str(k), 0) + int(v)
            rec["poll"] = poll_acc
        # 风险
        elif stage == "guard" and event == "banned_suspect":
            rec["guards"].append({"reason": str(data.get("reason") or "?"),
                                  "ts": ts,
                                  "detail": {k: v for k, v in data.items()
                                             if k != "reason"}})
        # 匹配/战斗结算
        elif stage == "match" and event == "start":
            rec["match"] = {"start": dict(data), "end": None}
        elif stage == "match" and event == "end":
            rec["match"] = rec["match"] or {"start": None}
            rec["match"]["end"] = dict(data)
        elif stage == "battle" and event == "match_start":
            rec["match"] = rec["match"] or {"start": None, "end": None}
            rec["match"]["start"] = dict(data)
        elif stage == "battle" and event == "match_end":
            rec["match"] = rec["match"] or {"start": None}
            rec["match"]["end"] = dict(data)
        # 脚本开发：决策/状态
        elif stage == "script" and event == "decision":
            rec["decisions"] += 1
            rule = str(data.get("rule") or "")
            rec["decision_rules"][rule] = rec["decision_rules"].get(rule, 0) + 1
        elif stage == "state" and event == "snapshot":
            rec["snapshots"] += 1
        elif stage == "round" and event == "end":
            rec["rounds"].append(dict(data))
        elif event == "session_start" and rec["name"] == "":
            rec["name"] = str(data.get("session") or "")

        if level == "ERROR":
            rec["errors"] += 1
            if len(rec["error_samples"]) < _MAX_ERRORS:
                rec["error_samples"].append({
                    "stage": stage, "event": event,
                    "data": str(data)[:200], "ts": ts})

    # 轮询多轮合并 → 展示字段
    if poll_acc is not None:
        p95s = poll_acc.pop("_p95")
        gap_max = poll_acc.pop("_gap_max")
        poll_acc["gap_p95_45137"] = (round(sum(p95s) / len(p95s), 1)
                                     if p95s else None)
        poll_acc["gap_p95_max"] = round(max(p95s), 1) if p95s else None
        poll_acc["gap_max_45137"] = gap_max
        for fld in ("seconds", "sent_45137", "sent_45139",
                    "rx_bytes", "rx_frames"):
            v = poll_acc.get(fld)
            if isinstance(v, float):
                poll_acc[fld] = int(v) if v.is_integer() else round(v, 2)
        rec["poll"] = poll_acc

    # 阶段聚合
    for name, agg in stage_raw.items():
        ds = agg.pop("durations")
        agg["avg_ms"] = round(sum(ds) / len(ds), 1) if ds else None
        agg["p95_ms"] = _pct(ds, 95)
        agg["max_ms"] = round(max(ds), 1) if ds else None
        rec["stages"][name] = agg

    if rec["name"] == "":
        sid = rec["session_id"]
        parts = sid.split("_")
        rec["name"] = "_".join(parts[2:-1]) if len(parts) > 3 else sid
        rec["client"] = _client_of(rec["name"], sid)
    rec["ok"] = (rec["errors"] == 0
                 and not any(v.get("fail") for v in rec["stages"].values())
                 and not rec["guards"])
    rec["failure"] = (rec["failures"][0]["reason"] if rec["failures"] else "")
    return rec


def _session_record(path):
    """带缓存的会话解析。"""
    try:
        st = os.stat(path)
        sig = (st.st_mtime, st.st_size)
    except OSError:
        sig = (0.0, 0)
    hit = _CACHE.get(path)
    if hit is not None and hit[0] == sig:
        return hit[1]
    rec = _parse_session(path)
    _CACHE[path] = (sig, rec)
    return rec


# ────────────────────────── 对外接口 ──────────────────────────

def load_sessions(limit=200):
    """返回最近的会话记录（新的在前）。"""
    files = _session_files()
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    limit = int(limit or 0)
    if limit > 0:
        files = files[:limit]
    out = []
    for p in files:
        try:
            out.append(_session_record(p))
        except Exception:                            # noqa: BLE001 - 后台永不抛
            continue
    return out


def _session_rows(recs):
    """会话记录 → 表格行。"""
    rows = []
    for r in recs:
        key = r.get("key") or {}
        poll = r.get("poll") or {}
        match = r.get("match") or {}
        end = match.get("end") or {}
        rows.append({
            "file": r["file"],
            "client": r["client"],
            "started": r["started_str"],
            "duration_s": r["duration_s"],
            "events": r["events"],
            "ended": bool(r.get("ended")),
            "ok": bool(r.get("ok")),
            "failure": r.get("failure") or "",
            "guard_count": len(r.get("guards") or []),
            "key_rate": key.get("rate"),
            "key_elapsed_ms": key.get("elapsed_ms"),
            "poll_p95": poll.get("gap_p95_max", poll.get("gap_p95_45137")),
            "poll_p95_avg": poll.get("gap_p95_45137"),
            "poll_rounds": poll.get("rounds"),
            "sent_45137": poll.get("sent_45137"),
            "rx_bytes": poll.get("rx_bytes"),
            "disconnect": poll.get("disconnect") or "",
            "match": ({"won": end.get("won"), "rounds": end.get("roundNum")
                       or end.get("rounds") or 0} if end else None),
            "decisions": r.get("decisions") or 0,
        })
    return rows


def sessions(limit=100):
    """会话列表行（新的在前）。"""
    return _session_rows(load_sessions(limit=limit))


def summary(limit=500):
    """后台汇总：会话数/阶段耗时/密钥/轮询/风险/命令/匹配/决策/趋势。"""
    recs = load_sessions(limit=limit)
    out = {
        "dir": DIR,
        "generated_at": _fmt_time(time.time()),
        "sessions": len(recs),
        "ended": sum(1 for r in recs if r.get("ended")),
        "active": sum(1 for r in recs if not r.get("ended")),
        "events": sum(int(r.get("events") or 0) for r in recs),
        "clients": {},
        "duration_s": round(sum(float(r.get("duration_s") or 0)
                                for r in recs), 2),
        "failure_sessions": sum(1 for r in recs if r.get("failures")),
        "failure_reasons": [],
        "stages": {},
        "key": {"sessions": 0, "avg_rate": None, "min_rate": None,
                "avg_elapsed_ms": None, "max_elapsed_ms": None},
        "poll": {"sessions": 0, "seconds": 0.0, "sent_45137": 0,
                 "sent_45139": 0, "rx_bytes": 0, "rx_frames": 0,
                 "p95_avg": None, "p95_max": None, "disconnects": 0},
        "guards": {"sessions": 0, "total": 0, "reasons": []},
        "net_sent": {},
        "net_recv": {},
        "matches": {"matched": 0, "total": 0, "win": 0, "lose": 0,
                    "other": 0, "rounds": 0, "avg_rounds": None},
        "decisions": 0,
        "decision_rules": {},
        "snapshots": 0,
        "trend": [],
        "recent": [],
    }
    fail_counter = {}
    guard_counter = {}
    stage_acc = {}
    key_rates = []
    key_elapsed = []
    poll_p95 = []
    poll_p95_max = []
    match_rounds = []
    day_acc = {}

    for r in recs:
        out["clients"][r["client"]] = out["clients"].get(r["client"], 0) + 1
        for stage, agg in (r.get("stages") or {}).items():
            acc = stage_acc.setdefault(stage, {"sessions": 0, "count": 0,
                                               "ok": 0, "fail": 0,
                                               "_wsum": 0.0, "max_ms": None,
                                               "p95_max": None, "error": ""})
            acc["sessions"] += 1
            acc["count"] += int(agg.get("count") or 0)
            acc["ok"] += int(agg.get("ok") or 0)
            acc["fail"] += int(agg.get("fail") or 0)
            if agg.get("avg_ms") and agg.get("count"):
                acc["_wsum"] += float(agg["avg_ms"]) * int(agg["count"])
            if agg.get("max_ms") is not None:
                acc["max_ms"] = (agg["max_ms"] if acc["max_ms"] is None
                                 else max(acc["max_ms"], agg["max_ms"]))
            if agg.get("p95_ms") is not None:
                acc["p95_max"] = (agg["p95_ms"] if acc["p95_max"] is None
                                  else max(acc["p95_max"], agg["p95_ms"]))
            if agg.get("error") and not acc["error"]:
                acc["error"] = agg["error"][:160]

        for f in (r.get("failures") or []):
            reason = str(f.get("reason") or "?")[:120]
            if "token_refresh_fail" in reason:
                reason = "token_refresh_fail"
            fail_counter[reason] = fail_counter.get(reason, 0) + 1

        k = r.get("key")
        if k:
            out["key"]["sessions"] += 1
            if isinstance(k.get("rate"), (int, float)):
                key_rates.append(float(k["rate"]))
            if isinstance(k.get("elapsed_ms"), (int, float)):
                key_elapsed.append(float(k["elapsed_ms"]))

        p = r.get("poll")
        if p:
            out["poll"]["sessions"] += 1
            for fld in ("seconds", "sent_45137", "sent_45139",
                        "rx_bytes", "rx_frames"):
                v = p.get(fld)
                if isinstance(v, (int, float)):
                    out["poll"][fld] = round(out["poll"][fld] + float(v), 2)
            if isinstance(p.get("gap_p95_45137"), (int, float)):
                poll_p95.append(float(p["gap_p95_45137"]))
            if isinstance(p.get("gap_p95_max"), (int, float)):
                poll_p95_max.append(float(p["gap_p95_max"]))
            if p.get("disconnect"):
                out["poll"]["disconnects"] += 1

        g = r.get("guards") or []
        if g:
            out["guards"]["sessions"] += 1
            out["guards"]["total"] += len(g)
            for item in g:
                reason = str(item.get("reason") or "?")
                guard_counter[reason] = guard_counter.get(reason, 0) + 1

        for cmd, n in (r.get("net_sent") or {}).items():
            out["net_sent"][cmd] = out["net_sent"].get(cmd, 0) + int(n)
        for cmd, n in (r.get("net_recv") or {}).items():
            out["net_recv"][cmd] = out["net_recv"].get(cmd, 0) + int(n)

        m = r.get("match") or {}
        if m.get("start"):
            out["matches"]["matched"] += 1
        if m.get("end"):
            end = m["end"]
            out["matches"]["total"] += 1
            won = end.get("won")
            if won is True:
                out["matches"]["win"] += 1
            elif won is False:
                out["matches"]["lose"] += 1
            else:
                out["matches"]["other"] += 1
            rn = end.get("roundNum") or end.get("rounds")
            if isinstance(rn, (int, float)):
                match_rounds.append(float(rn))
                out["matches"]["rounds"] += int(rn)

        out["decisions"] += int(r.get("decisions") or 0)
        for rule, n in (r.get("decision_rules") or {}).items():
            out["decision_rules"][rule] = out["decision_rules"].get(rule, 0) + int(n)
        out["snapshots"] += int(r.get("snapshots") or 0)

        # 趋势（按会话开始日期，最近 14 天）
        try:
            day = time.strftime("%Y-%m-%d", time.localtime(float(r["mtime"])))
        except (TypeError, ValueError, OSError):
            day = "?"
        d = day_acc.setdefault(day, {"sessions": 0, "fail": 0, "guards": 0,
                                     "clients": {}})
        d["sessions"] += 1
        if r.get("failures"):
            d["fail"] += 1
        d["guards"] += len(g)
        d["clients"][r["client"]] = d["clients"].get(r["client"], 0) + 1

    # --- 收尾聚合 ---
    for name, acc in stage_acc.items():
        acc["avg_ms"] = (round(acc.pop("_wsum") / acc["count"], 1)
                         if acc["count"] else None)
    out["stages"] = stage_acc
    out["failure_reasons"] = sorted(fail_counter.items(),
                                    key=lambda kv: -kv[1])[:10]
    out["guards"]["reasons"] = sorted(guard_counter.items(),
                                      key=lambda kv: -kv[1])[:10]
    out["key"]["avg_rate"] = (round(sum(key_rates) / len(key_rates), 3)
                              if key_rates else None)
    out["key"]["min_rate"] = round(min(key_rates), 3) if key_rates else None
    out["key"]["avg_elapsed_ms"] = (round(sum(key_elapsed) / len(key_elapsed), 1)
                                    if key_elapsed else None)
    out["key"]["max_elapsed_ms"] = round(max(key_elapsed), 1) if key_elapsed else None
    out["poll"]["p95_avg"] = (round(sum(poll_p95) / len(poll_p95), 1)
                              if poll_p95 else None)
    out["poll"]["p95_max"] = (round(max(poll_p95_max), 1) if poll_p95_max
                              else (round(max(poll_p95), 1) if poll_p95 else None))
    if out["matches"]["total"]:
        out["matches"]["avg_rounds"] = round(
            out["matches"]["rounds"] / out["matches"]["total"], 1)
        out["matches"]["rate"] = round(
            100.0 * out["matches"]["win"] / out["matches"]["total"], 1)
    else:
        out["matches"]["rate"] = None

    # 趋势：最近 14 天（含无会话的日期）
    today = time.localtime()
    days = []
    for i in range(13, -1, -1):
        t = time.time() - i * 86400
        day = time.strftime("%Y-%m-%d", time.localtime(t))
        d = day_acc.get(day) or {"sessions": 0, "fail": 0, "guards": 0,
                                 "clients": {}}
        days.append({"date": day,
                     "label": day[5:].replace("-", "/"),
                     "sessions": d["sessions"],
                     "fail": d["fail"],
                     "guards": d["guards"],
                     "clients": d["clients"]})
    out["trend"] = days
    out["recent"] = _session_rows(recs)[:10]
    return out


def _safe_session_path(name):
    """校验 file 名为纯 basename 且存在于 DIR；非法返回 None（防路径穿越）。"""
    if not name or not isinstance(name, str):
        return None
    name = name.strip()
    if os.path.basename(name) != name or name in (".", ".."):
        return None
    if "/" in name or "\\" in name or ".." in name:
        return None
    if not (name.startswith("session_") and name.endswith(".jsonl")):
        return None
    path = os.path.join(DIR, name)
    if not os.path.isfile(path):
        return None
    return path


def session_detail(name, limit=1000):
    """单会话明细：事件列表 + 阶段聚合。非法/不存在返回 {"error": ...}。"""
    path = _safe_session_path(name)
    if path is None:
        return {"error": "非法或不存在会话文件: %s" % (name,)}
    events, _bad = _load_events(path)
    rec = _session_record(path)
    limit = max(1, int(limit or 1000))
    evs = []
    for e in events[-limit:]:
        data = e.get("data")
        if isinstance(data, dict):
            data = {k: v for k, v in list(data.items())[:20]}
        evs.append({"ts": e.get("ts"), "stage": e.get("stage"),
                    "event": e.get("event"), "level": e.get("level") or "",
                    "data": data})
    return {
        "file": rec["file"],
        "session_id": rec["session_id"],
        "name": rec["name"],
        "client": rec["client"],
        "started": rec["started_str"],
        "duration_s": rec["duration_s"],
        "ended": rec["ended"],
        "events_total": len(events),
        "events_shown": len(evs),
        "stages": rec["stages"],
        "failures": rec["failures"],
        "guards": rec["guards"],
        "key": rec["key"],
        "poll": rec["poll"],
        "match": rec["match"],
        "decisions": rec["decisions"],
        "decision_rules": rec["decision_rules"],
        "snapshots": rec["snapshots"],
        "last": rec["last"],
        "events": evs,
    }


def live(age_s=300):
    """运行中/最近结束的会话（按文件 mtime 判断活跃度）。"""
    now = time.time()
    out = []
    for r in load_sessions(limit=50):
        age = now - float(r.get("mtime") or 0)
        if age > float(age_s):
            continue
        if not r.get("ended"):
            status = "running"
        else:
            status = "just_ended"
        out.append({
            "file": r["file"],
            "session_id": r["session_id"],
            "client": r["client"],
            "age_s": round(age, 1),
            "events": r["events"],
            "status": status,
            "last": r.get("last"),
            "duration_s": r.get("duration_s"),
        })
    out.sort(key=lambda x: x["age_s"])
    return out


def export_csv():
    """会话级 CSV（带 BOM，Excel 直接打开不乱码）。"""
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["会话文件", "客户端", "开始时间", "时长s", "事件数",
                 "已结束", "正常", "失败原因", "风险数", "密钥命中率",
                 "密钥恢复ms", "轮询p95ms", "45137发送", "收包字节",
                 "断线", "对局结果", "回合", "决策数"])
    for r in sessions(limit=1000):
        m = r.get("match") or {}
        won = m.get("won") if m else None
        result = ("胜" if won is True else ("负" if won is False
                                            else ("平/未知" if m else "")))
        wr.writerow([r["file"], r["client"], r["started"],
                     r["duration_s"] if r["duration_s"] is not None else "",
                     r["events"], "是" if r["ended"] else "否",
                     "是" if r["ok"] else "否", r["failure"],
                     r["guard_count"],
                     r["key_rate"] if r["key_rate"] is not None else "",
                     r["key_elapsed_ms"] if r["key_elapsed_ms"] is not None else "",
                     r["poll_p95"] if r["poll_p95"] is not None else "",
                     r["sent_45137"] if r["sent_45137"] is not None else "",
                     r["rx_bytes"] if r["rx_bytes"] is not None else "",
                     r["disconnect"], result, (m.get("rounds") if m else ""),
                     r["decisions"]])
    return "\ufeff" + buf.getvalue()


if __name__ == "__main__":
    # 命令行自检：python telemetry_session.py [--json]
    import sys
    payload = summary()
    if "--json" in sys.argv:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("埋点目录: %s" % payload["dir"])
        print("会话: %d（结束 %d / 进行中 %d），事件 %d"
              % (payload["sessions"], payload["ended"],
                 payload["active"], payload["events"]))
        print("客户端: %s" % payload["clients"])
        print("阶段耗时:")
        for name, a in payload["stages"].items():
            print("  %-16s 次数=%-4d 成功/失败=%d/%d 平均=%sms p95=%sms 最大=%sms"
                  % (name, a["count"], a["ok"], a["fail"],
                     a.get("avg_ms"), a.get("p95_max"), a.get("max_ms")))
        print("密钥: %s" % payload["key"])
        print("轮询: %s" % payload["poll"])
        print("风险: %s" % payload["guards"])
        print("匹配: %s" % payload["matches"])
        print("决策: %d 条 %s；快照 %d 条"
              % (payload["decisions"], payload["decision_rules"],
                 payload["snapshots"]))
        print("失败原因: %s" % payload["failure_reasons"])
