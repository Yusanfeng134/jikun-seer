# -*- coding: utf-8 -*-
"""风控保护：账号限制/异常操作冷却记录（客户端本地）。

用途：
- 服务器返回 45137 空回执（疑似限制）→ 记录 30 分钟起的冷却，期间不允许自动开始
- 对局内技能连续无效 / 换宠不同步 / 连续换宠未出手 → 记录 60 分钟冷却
- GUI 与后台守护进程共用同一份冷却文件，防止用户反复点开始加重限制
"""
from contextlib import contextmanager
import json
import threading
import urllib.request
import os
import time
import tempfile

import client_paths as CP


def _path(uid):
    try:
        return os.path.join(str(CP.WORK), "risk_%s.json" % int(uid or 0))
    except Exception:                      # noqa: BLE001
        return ""


def _write(p, data):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=os.path.dirname(p),
                                     delete=False) as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    try:
        os.replace(fh.name, p)
    except OSError:
        os.unlink(fh.name)
        raise


@contextmanager
def _locked(path):
    """只保护本机的读改写。网络请求在锁外，GUI 与 daemon 使用同一把文件锁。"""
    with _thread_lock:
        if os.name != "nt":
            yield
            return
        import msvcrt
        lock_path = os.path.join(os.path.dirname(path), ".risk_guard.lock")
        with open(lock_path, "a+b") as handle:
            handle.seek(0)
            end = time.monotonic() + 1.5
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise
                    time.sleep(.015)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


_thread_lock = threading.Lock()


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                return {}
            if "ts_epoch" not in data:
                # 兼容旧客户端。用同一个打开句柄的 mtime，避免先读到旧数据再取到新文件的时间。
                data["ts_epoch"] = os.fstat(f.fileno()).st_mtime
            return data
    except (FileNotFoundError, ValueError):
        return {}


def _active(data, now):
    return [dict((k, v) for k, v in row.items() if k != "pending")
            for row in [data] + list(data.get("pending") or [])
            if isinstance(row, dict) and float(row.get("until") or 0) > now]


def _store(path, rows):
    # 较晚且更长的记录覆盖旧记录。旧长冷却下的新短冷却须单独留存。
    kept = []
    longest = 0
    for row in sorted(rows, key=lambda x: float(x["ts_epoch"]), reverse=True):
        if float(row["until"]) > longest:
            longest = float(row["until"])
            kept.append(row)
    data = dict(kept[-1])
    if len(kept) > 1:
        data["pending"] = kept[:-1]
    _write(path, data)
    return longest


def _note(uid, reason, minutes, soft):
    path = _path(uid)
    if not path:
        return 0
    try:
        with _locked(path):
            now = time.time()
            current = _load(path)
            active = _active(current, now)
            if soft:
                hits = 0
                for row in [current] + active:
                    if now - float(row.get("last_ts") or 0) < 2 * 3600:
                        hits = max(hits, int(row.get("hits") or 0))
                minutes = min(60, max(1, int(minutes)) * (2 ** min(hits, 2)))
            else:
                minutes = max(1, int(minutes))
            data = {"uid": int(uid or 0), "reason": str(reason or "风控保护"),
                    "until": now + minutes * 60, "ts_epoch": now,
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))}
            extra = dict(hits=hits+1, last_ts=now) if soft else {}
            data.update(extra)
            longest = _store(path, active + [data])
        try:
            import risk_telemetry as _RTE
            _RTE.record("cooldown_set", uid=int(uid or 0), reason=data["reason"],
                        minutes=minutes, **(dict(hits=hits+1, soft=True) if soft else {}))
        except Exception:  # noqa: BLE001
            pass
        return max(1, int((longest - now + 59) // 60))
    except Exception:  # noqa: BLE001
        return 0


def note(uid, reason, minutes):
    return bool(_note(uid, reason, minutes, False))


def note_soft(uid, reason, base_minutes=10):
    """短冷却，2 小时内重复触发递增，上限 60 分钟。"""
    return _note(uid, reason, base_minutes, True)


def _clear_time(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    now = time.time()
    return value if 0 < value <= now and now - value <= 7 * 86400 else 0


def fetch_clear(uid, timeout=3.0):
    """只读取固定发布源的本账号指令。禁止使用缓存、错误响应、未来时间或其他账号的记录。"""
    try:
        key = str(int(uid))
        base = str(CP.UPDATE_URL or "")
        if int(key) <= 0 or not base.startswith("https://"):
            return 0
        url = base.rsplit("/", 1)[0] + "/cooldown_clear.json"
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "Pragma": "no-cache",
                                                   "User-Agent": "SeerPeakClient/%s" % CP.VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.geturl() != url:
                return 0
            body = response.read(512001)
        if len(body) > 512000:
            return 0
        item = json.loads(body.decode("utf-8-sig"))["clears"][key]
        return _clear_time(item["ts"])
    except Exception:  # noqa: BLE001
        return 0


def apply_admin_clear(uid, issued, switch_until=0):
    """返回 (文件冷却已变更, 本次切号冷却可清除)。不改服务器状态，不自动开始。"""
    path = _path(uid)
    issued = _clear_time(issued)
    if not path or not issued:
        return False, False
    changed = False
    now = time.time()
    switch = bool(switch_until > now and 0 < switch_until - 600 < issued)
    try:
        with _locked(path):
            data = _load(path)
            if data and int(data.get("uid", uid)) != int(uid):
                return False, False
            active = _active(data, now)
            remaining = [row for row in active if not (int(row.get("uid", uid)) == int(uid)
                         and 0 < float(row.get("ts_epoch") or 0) < issued)]
            if len(remaining) != len(active):
                if remaining:
                    _store(path, remaining)
                else:
                    os.remove(path)
                changed = True
    except Exception:  # noqa: BLE001
        return False, False
    if changed or switch:
        try:
            import risk_telemetry as rt
            rt.record("cooldown_admin_clear", uid=int(uid), file_cleared=changed,
                      switch_cleared=switch, remaining=bool(remaining))
        except Exception:  # noqa: BLE001
            pass
    return changed, switch


def purge_legacy_switch(uid):
    """v1.9.7: 删除旧版本遗留的“同机切换账号”冷却；其它冷却保留。"""
    p = _path(uid)
    if not p or not os.path.isfile(p):
        return 0
    try:
        with _locked(p):
            data = _load(p)
            raw = [data] + list(data.get("pending") or [])
            rows = []
            for row in raw:
                if not isinstance(row, dict):
                    continue
                row = dict(row)
                row.setdefault("ts_epoch", float(data.get("ts_epoch") or 0))
                row.setdefault("until", 0)
                rows.append(row)
            now = time.time()
            keep = [r for r in rows
                    if str(r.get("reason") or "") != "同机切换账号"
                    and float(r.get("until") or 0) > now]
            removed = len(rows) - len(keep)
            if not removed:
                return 0
            if keep:
                _store(p, keep)
            else:
                os.remove(p)
            return removed
    except Exception:                      # noqa: BLE001
        return 0


def check(uid):
    """返回 (until_ts, reason, ts_str) 若仍在冷却；否则 None。"""
    p = _path(uid)
    if not p or not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        until = float(d.get("until") or 0)
        if until > time.time():
            return (until, str(d.get("reason") or "风控保护"),
                    str(d.get("ts") or ""))
    except Exception:                      # noqa: BLE001
        return None
    return None


def clear(uid):
    try:
        p = _path(uid)
        if p:
            with _locked(p):
                if os.path.isfile(p):
                    os.remove(p)
    except Exception:                      # noqa: BLE001
        pass


def fmt(ts):
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:                      # noqa: BLE001
        return "--"
