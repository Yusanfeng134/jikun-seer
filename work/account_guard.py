# -*- coding: utf-8 -*-
"""同机多号检测：记录本机登录过的账号，切换账号时提示"一台电脑只测一个号"。

说明：
- 只在本机保存 UID 与时间，不上传、不关联任何账号密码；
- 24 小时内登录过其它 UID → 提示；
- active_account.json 用于发现"本机可能还有另一个账号在跑"（10 分钟内）。
"""
import json
import os
import time

import client_paths as CP

_HIST = os.path.join(str(CP.WORK), "account_history.json")
_ACTIVE = os.path.join(str(CP.WORK), "active_account.json")
_WINDOW_SAFE = 24 * 3600
_WINDOW_ACTIVE = 10 * 60


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else default
    except Exception:                      # noqa: BLE001
        return default


def _save(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:                      # noqa: BLE001
        pass


def note_login(uid):
    """记录一次登录，返回本机其它账号与是否需要提示。"""
    try:
        uid = str(int(uid))
    except (TypeError, ValueError):
        return {"others": [], "active_other": "", "warn": False}
    now = time.time()
    d = _load(_HIST, {})
    uids = d.get("uids")
    if not isinstance(uids, dict):
        uids = {}
    others = []
    for k, v in list(uids.items()):
        try:
            last = float((v or {}).get("last_ts") or 0)
        except (TypeError, ValueError):
            last = 0
        if k != uid and now - last < _WINDOW_SAFE:
            others.append(k)
    active_other = ""
    a = _load(_ACTIVE, {})
    try:
        if (a.get("uid") and str(a.get("uid")) != uid
                and now - float(a.get("ts") or 0) < _WINDOW_ACTIVE):
            active_other = str(a.get("uid"))
    except (TypeError, ValueError):
        active_other = ""
    uids[uid] = {"last_ts": now,
                 "count": int((uids.get(uid) or {}).get("count") or 0) + 1}
    # 只保留最近 14 天的记录
    for k in list(uids.keys()):
        try:
            if now - float((uids[k] or {}).get("last_ts") or 0) > 14 * 86400:
                uids.pop(k, None)
        except (TypeError, ValueError):
            uids.pop(k, None)
    d["uids"] = uids
    d["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    # 仅实际切换账号时触发，同号重新登录不会延长冷却。
    previous = str(d.get("last_uid") or a.get("uid") or "")
    warn = bool(active_other or (others and previous != uid))
    d["last_uid"] = uid
    _save(_HIST, d)
    try:
        _save(_ACTIVE, {"uid": uid, "pid": os.getpid(), "ts": now})
    except Exception:                      # noqa: BLE001
        pass
    return {"others": sorted(others), "active_other": active_other,
            "warn": bool(warn)}


def mark_logout(uid):
    try:
        uid = str(int(uid))
    except (TypeError, ValueError):
        return
    a = _load(_ACTIVE, {})
    if str(a.get("uid") or "") == uid:
        _save(_ACTIVE, {})
