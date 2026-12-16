# -*- coding: utf-8 -*-
"""v1.6.8 日志监控：发现新日志包后自动分析关键风险标记，写入报告。

监控项：
- CRASH_GUARD / ModuleNotFoundError（启动崩溃熔断）
- BP 未被服务器采纳 / 安全认输（bp_mismatch）
- HP 未下发 / anomaly_hp_unknown（0/0 无动作保护）
- 异常对局自检 / reason=1（异常收尾）
- 匹配被拒 / 会话断开
- v1.9.6 起结算观察同时覆盖 3v3 和 6v6，按 battle_id 汇总 BP 兜底和正常采纳的确认胜率。
- v1.9.5 起按局和动作归并 6v6 等待、恢复、超时和中止。单包口径，跨包不可直接累加。
"""
from collections import Counter
import json
import os
import re
import time
import urllib.request
import zipfile

WORK = r"E:\seer研究室\work"
LOG_DIR = os.path.join(WORK, "admin_cache", "logs")
STATE = os.path.join(WORK, "v168_monitor_state.json")
REPORT = os.path.join(WORK, "v168_monitor_report.md")
LAST = os.path.join(WORK, "v168_last_summary.json")
ALERT = os.path.join(WORK, "v168_alert.json")
LOGF = os.path.join(WORK, "v168_monitor.log")
API = "http://127.0.0.1:8765"
INTERVAL = 120


def _log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOGF, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def _get(path):
    with urllib.request.urlopen(API + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _load_state():
    try:
        with open(STATE, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:                  # noqa: BLE001
        return {}


def _save_state(d):
    try:
        with open(STATE, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass


def _merged_logs(z):
    # GUI mirrors session lines with an extra display timestamp.
    sessions = Counter()
    gui = []
    for name in z.namelist():
        if not name.lower().endswith((".log", ".txt")):
            continue
        base = os.path.basename(name)
        lines = z.read(name).decode("utf-8", "replace").splitlines()
        if base.startswith("gui_"):
            gui.append((base[4:], lines))
            continue
        for line in lines:
            if base.startswith("session_"):
                sessions[base[8:], line] += 1
            yield line
    for suffix, lines in gui:
        for line in lines:
            key = suffix, re.sub(r"^\[\d\d:\d\d:\d\d\] (?=\[\d\d:\d\d:\d\d\])", "", line)
            if sessions[key]:
                sessions[key] -= 1
            else:
                yield line


def _bp_metrics(rows):
    """One verified outcome per battle. Incomplete and ambiguous results stay separate."""
    settled, incomplete, unknown = {}, set(), set()
    for e in rows:
        if e.get("kind") != "bp_result" or not e.get("battle_id"):
            continue
        key = (str(e.get("uid") or ""), str(e["battle_id"]))
        if not e.get("completed"):
            incomplete.add(key)
        elif (not e.get("verified") or not isinstance(e.get("fallback"), bool)
              or not isinstance(e.get("won"), bool)):
            unknown.add(key)
        else:
            settled.setdefault(key, set()).add((e["fallback"], e["won"]))
    result = {}
    for name, fallback in (("fallback", True), ("normal", False)):
        scores = [next(iter(values))[1] for values in settled.values()
                  if len(values) == 1 and next(iter(values))[0] is fallback]
        result[name] = dict(games=len(scores), wins=sum(scores),
                            win_pct=round(100*sum(scores)/len(scores), 1) if scores else None)
    result["unknown"] = len(unknown-settled.keys()) + sum(len(s)>1 for s in settled.values())
    result["incomplete"] = len(incomplete-unknown-settled.keys())
    return result


def _risk_summary(raw, uid, version):
    """Per-package structured events, scoped to the uploading account and version."""
    records, seen = [], set()
    for line in raw.splitlines():
        try:
            e = json.loads(line)
            if not isinstance(e, dict):
                continue
            if (uid and str(e.get("uid") or "") != str(uid)) or (
                    version and str(e.get("version") or "") != version):
                continue
            ms = int(e.get("ts_ms") or 0)
            key = json.dumps(e, sort_keys=True, ensure_ascii=False)
            if key in seen:
                continue
            seen.add(key)
            records.append((ms, e))
        except (TypeError, ValueError, OverflowError):
            continue
    reasons, refusals, recent = Counter(), Counter(), {}
    admin_clears = 0
    notified = {"match_rejected_45139": "match", "match_rejected": "match",
                "enter_peak_rejected": "enter", "enter_peak_blocked": "enter"}
    slow, resumed, aborted, closed, signals = set(), set(), set(), set(), {}
    for ms, e in sorted(records, key=lambda row: row[0]):
        kind = str(e.get("kind") or "")
        session = str(e.get("session") or "")
        actor = str(e.get("uid") or "")
        pid = str(e.get("pid") or "")
        if kind == "anomaly_abort":
            reasons[str(e.get("reason") or "unknown")] += 1
        if kind == "cooldown_admin_clear":
            admin_clears += 1
        if kind in notified or kind == "enter_peak_timeout":
            category = notified.get(kind, "entry_timeout")
            if kind == "enter_peak_blocked":
                code = e.get("code")
                if code == "timeout":
                    category = "entry_timeout"
                elif code in ("lineup", "time_window", "official_client", "missing_entry"):
                    continue
            key = actor, session, pid, category
            if session and pid and ms and key in recent:
                other, last = recent[key]
                if other != kind and 0 <= ms - last < 1500:
                    del recent[key]
                    continue
            if ms:
                recent[key] = kind, ms
            refusals[category] += 1
        if not (e.get("battle_id") and e.get("action") and str(e.get("mode")) in ("1", "2")):
            continue
        action = actor, session, pid, str(e["battle_id"]), str(e["action"])
        if kind == "settle_miss":
            slow.add(action)
            signals[action] = str(e.get("signal") or "unknown")
        elif kind == "settle_abort":
            aborted.add(action)
        elif kind == "settle_result" and e.get("result") in (
                "matched", "unexpected_skill", "zero_skill", "actor_changed") and not e.get("after_abort"):
            resumed.add(action)
        elif kind == "settle_interrupted" and e.get("reason") in ("closed", "send_error"):
            closed.add(action)
    timeouts = refusals.pop("entry_timeout", 0)
    return dict(abort_reasons=dict(reasons), refusals=dict(refusals), entry_timeouts=timeouts,
                admin_clears=admin_clears,
                bp=_bp_metrics(e for _, e in records),
                settlement=dict(windows=len(slow), resumed=len((resumed & slow) - aborted),
                                aborted=len(aborted), closed=len(closed),
                                signals=dict(Counter(signals.values()))))


def _analyze_zip(name, row):
    fp = os.path.join(LOG_DIR, name)
    info = {
        "file": name, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "uid": str(row.get("uid") or ""),
        "version": str(row.get("version") or ""),
        "games": int(row.get("games") or 0),
        "crash_guard": 0, "module_error": 0,
        "bp_mismatch": 0, "hp_unknown": 0,
        "anomaly": 0, "no_ack40": 0,
        "reject": 0, "disconnect": 0,
        "battles": [],
    }
    try:
        with zipfile.ZipFile(fp) as z:
            meta = {}
            try:
                meta = json.loads(z.read("meta.json").decode("utf-8"))
            except Exception:          # noqa: BLE001
                pass
            info["uid"] = str(meta.get("uid") or info["uid"])
            info["version"] = str(meta.get("version") or info["version"])
            text = "\n".join(_merged_logs(z))
            if "risk_events.jsonl" in z.namelist():
                info.update(_risk_summary(z.read("risk_events.jsonl"), info["uid"], info["version"]))
            info["crash_guard"] = len(re.findall(r"CRASH_GUARD", text))
            info["module_error"] = len(re.findall(
                r"ModuleNotFoundError|SELFCHECK_FAIL", text))
            info["bp_mismatch"] = len(re.findall(
                r"BP 未被服务器采纳|服务器实际出战与 BP|bp_mismatch", text))
            info["hp_unknown"] = len(re.findall(
                r"HP 未下发|anomaly_hp_unknown", text))
            info["anomaly"] = len(re.findall(r"异常对局自检|异常收尾", text))
            info["no_ack40"] = len(re.findall(r"40 秒无任何回包|40秒无任何回包", text))
            info["reject"] = len(re.findall(r"匹配被拒", text))
            info["disconnect"] = len(re.findall(r"会话已断开|连接已断开", text))
            try:
                bc = json.loads(z.read("battle_cache.json").decode("utf-8"))
                recs = bc if isinstance(bc, list) else (bc.get("records") or [])
                for b in recs[:20]:
                    info["battles"].append({
                        "ts": b.get("ts") or b.get("time"),
                        "mode": b.get("mode"),
                        "rounds": b.get("rounds"),
                        "reason": b.get("reason"),
                        "result": b.get("result"),
                    })
            except Exception:          # noqa: BLE001
                pass
    except Exception as e:             # noqa: BLE001
        info["error"] = repr(e)[:200]
    return info


def _write_report(items):
    lines = []
    if not os.path.isfile(REPORT):
        lines.append("# v1.6.8 日志监控报告\n")
        lines.append("自动监控启动：%s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    for it in items:
        bt = "; ".join(
            "%s %s %s回合 reason=%s" % (b.get("ts"), b.get("mode"),
                                        b.get("rounds"), b.get("reason"))
            for b in it["battles"][:6])
        lines.append(
            "\n## %s\n\n- 文件：`%s`\n- UID：%s ｜ 版本：%s ｜ 对局 %d\n"
            "- 启动熔断/模块错误：%d / %d\n- BP未采纳：%d ｜ HP未下发：%d\n"
            "- 异常收尾关键词：%d ｜ 40秒无回包：%d\n- 全包匹配被拒关键词 %d ｜ 断线提示 %d\n"
            "%s%s\n" % (
                it["ts"], it["file"], it["uid"], it["version"], it["games"],
                it["crash_guard"], it["module_error"],
                it["bp_mismatch"], it["hp_unknown"],
                it["anomaly"], it["no_ack40"],
                it["reject"], it["disconnect"],
                ("- 对局：%s\n" % bt) if bt else "",
                ("- 解析错误：%s\n" % it["error"]) if it.get("error") else ""))
        if "bp" in it:
            scores = it["bp"]
            for label, group in (("BP 兜底", "fallback"), ("正常采纳", "normal")):
                part = scores[group]
                rate = "%.1f%%" % part["win_pct"] if part["games"] else "无有效样本"
                lines.append("- 本包%s，%d 胜 / %d 局，胜率 %s\n"
                             % (label, part["wins"], part["games"], rate))
            lines.append("- 胜者或阵容未确认 %d 局，未完成 %d 局，均未纳入胜率\n"
                         % (scores["unknown"], scores["incomplete"]))
        if "settlement" in it:
            sw = it["settlement"]
            lines.append("- 本包同账号同版本结构化记录，两模式等待动作 %d，后续结算 %d，超时收尾 %d，连接中止 %d，最后观察 %s\n"
                         % (sw["windows"], sw["resumed"], sw["aborted"], sw["closed"],
                            "、".join("%s × %d" % pair for pair in sw["signals"].items()) or "无"))
            lines.append("- 结构化拒绝，进场 %d，匹配 %d（按进程和会话合并配对通知）\n"
                         % (it["refusals"].get("enter", 0), it["refusals"].get("match", 0)))
            lines.append("- 进场无回执 %d（与拒绝分开），管理员解除本地冷却 %d\n"
                         % (it.get("entry_timeouts", 0), it.get("admin_clears", 0)))
        if "abort_reasons" in it:
            reasons = it["abort_reasons"]
            lines.append("- 保护退出事件 %d 次（%s）\n" % (
                sum(reasons.values()), "、".join("%s × %d" % pair for pair in reasons.items()) or "无"))
    try:
        with open(REPORT, "a", encoding="utf-8") as fh:
            fh.write("".join(lines))
    except OSError:
        pass


def _alert(items):
    severe = [it for it in items if it["crash_guard"] or it["module_error"]
              or it["bp_mismatch"] or it["hp_unknown"] or it.get("settlement", {}).get("aborted")]
    if not severe:
        return
    try:
        with open(ALERT, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "items": severe},
                      fh, ensure_ascii=False, indent=1)
        _log("⚠ 发现风险标记包 %d 个 → v168_alert.json" % len(severe))
    except OSError:
        pass


def main():
    _log("v1.6.8~v1.9.31 监控启动，间隔 %ds" % INTERVAL)
    seen = set(_load_state().get("seen") or [])
    while True:
        try:
            data = _get("/api/admin/logs")
            rows = data.get("rows") or []
            v = [x for x in rows if str(x.get("version")) in ("1.6.8", "1.6.9", "1.6.10", "1.6.11", "1.7.0", "1.7.1", "1.8.0", "1.9.0", "1.9.1", "1.9.2", "1.9.3", "1.9.4", "1.9.5", "1.9.6", "1.9.7", "1.9.8", "1.9.9", "1.9.10", "1.9.11", "1.9.12", "1.9.13", "1.9.14", "1.9.15", "1.9.16", "1.9.17", "1.9.18", "1.9.19", "1.9.20", "1.9.21", "1.9.22", "1.9.23", "1.9.24", "1.9.25", "1.9.26", "1.9.27", "1.9.28", "1.9.29", "1.9.30", "1.9.31")]
            new = [x for x in v if x.get("name") not in seen]
            if new:
                items = []
                for row in new:
                    it = _analyze_zip(row.get("name"), row)
                    items.append(it)
                    seen.add(row.get("name"))
                    _log("新包 %s uid=%s markers crash=%d bp=%d hp=%d anomaly=%d"
                         % (it["file"], it["uid"], it["crash_guard"],
                            it["bp_mismatch"], it["hp_unknown"], it["anomaly"]))
                _write_report(items)
                _alert(items)
                _save_state({"seen": sorted(seen), "updated":
                             time.strftime("%Y-%m-%d %H:%M:%S")})
                try:
                    with open(LAST, "w", encoding="utf-8") as fh:
                        json.dump({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                   "items": items}, fh,
                                  ensure_ascii=False, indent=1)
                except OSError:
                    pass
            else:
                if not os.path.isfile(STATE):
                    _save_state({"seen": sorted(seen),
                                 "updated": time.strftime("%Y-%m-%d %H:%M:%S")})
        except Exception as e:         # noqa: BLE001
            _log("监控循环异常：%r" % (e,))
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
