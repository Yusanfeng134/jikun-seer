# -*- coding: utf-8 -*-
"""环境预检（v1.9.3）：启动后根据本机 mid 查询后台发布的环境状态。

数据来自 OSS seer/env_status.json（只含 env_id/状态/统计，不含账号明文）。
"""
import hashlib
import json
import os
import time
import threading
import tempfile
import urllib.request

import client_paths as CP

_UD = (CP.WORK if os.path.basename(str(CP.WORK).rstrip("\\/")).lower() == "userdata"
       else os.path.join(str(CP.WORK), "userdata"))
_CACHE_FILE = os.path.join(_UD, "env_status_cache.json")
_CACHE = {"ts": 0.0, "data": None}
_TTL = 600


def _url():
    base = str(getattr(CP, "UPDATE_URL", "") or "").strip()
    if "/" in base:
        return base.rsplit("/", 1)[0] + "/env_status.json"
    return ""


def machine_id():
    try:
        import log_uploader
        return str(log_uploader._machine_id() or "").strip().upper()
    except Exception:              # noqa: BLE001
        return ""


def env_id_of(mid):
    if not mid:
        return ""
    return "ENV-" + hashlib.sha1(str(mid).encode("utf-8")).hexdigest()[:10].upper()


_lock = threading.Lock()


def _valid(data):
    return (isinstance(data, dict) and isinstance(data.get("envs"), dict)
            and all(isinstance(v, dict) and v.get("level") in
                    ("allow", "clean", "watch", "contaminated", "unknown")
                    for v in data["envs"].values()))


def fetch(timeout=6.0, force=False):
    with _lock:
        now = time.monotonic()
        if not force and _CACHE["data"] is not None and now - _CACHE["ts"] < _TTL:
            return _CACHE["data"]
        try:
            req = urllib.request.Request(_url(), headers={
                "Cache-Control": "no-cache", "Pragma": "no-cache",
                "User-Agent": "SeerPeakClient/%s" % CP.VERSION})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = json.loads(response.read(500000).decode("utf-8"))
            if not _valid(data):
                raise ValueError("环境清单无效")
        except (OSError, ValueError, TypeError):
            data = _CACHE["data"]
            if data is None:
                try:
                    with open(_CACHE_FILE, encoding="utf-8") as fh:
                        data = json.load(fh)
                except (OSError, ValueError):
                    return None
            # 离线回退不能延长旧数据的有效期。
            return dict(data, _stale=True) if _valid(data) else None
        _CACHE.update(data=data, ts=now)
        temp = None
        try:
            directory = os.path.dirname(_CACHE_FILE)
            os.makedirs(directory, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=directory, encoding="utf-8",
                                             delete=False) as fh:
                temp = fh.name
                json.dump(data, fh, ensure_ascii=False)
            os.replace(temp, _CACHE_FILE)
        except OSError:
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
        return data


def check(force=False):
    """返回 {env_id, level, label, accounts, games, rejects, anomalies} 或 None。"""
    mid = machine_id()
    eid = env_id_of(mid)
    if not eid:
        return None
    data = fetch(force=force)
    if not isinstance(data, dict):
        return None
    item = (data.get("envs") or {}).get(eid)
    if not isinstance(item, dict):
        item = {"env_id": eid, "level": "unknown", "label": "未登记",
                "accounts": 0, "games": 0, "rejects": 0, "anomalies": 0}
    out = dict(item)
    out["env_id"] = eid
    out["stale"] = bool(data.get("_stale"))
    out["updated"] = str(data.get("updated") or "")
    return out
