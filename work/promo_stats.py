# -*- coding: utf-8 -*-
"""推广人数统计（客户端显示）。

数据来自后台发布的 OSS seer/promo_stats.json：
- bound：已绑定该推广码的账号数
- qualified：完成 3v3/6v6 双模式测试的合格人数
- week_new：本周新增合格人数
- min_3v3 / min_6v6：合格门槛
只做展示，不涉及账号身份信息。
"""
import json
import os
import time
import urllib.request

import client_paths as CP

_CACHE = {"ts": 0.0, "data": None}
_CACHE_FILE = os.path.join(
    CP.WORK if os.path.basename(str(CP.WORK).rstrip("\\/")).lower() == "userdata"
    else os.path.join(str(CP.WORK), "userdata"),
    "promo_stats_cache.json",
)
_TTL = 600


def _url():
    base = str(getattr(CP, "UPDATE_URL", "") or "").strip()
    if "/" in base:
        return base.rsplit("/", 1)[0] + "/promo_stats.json"
    return ""


def fetch(timeout=6.0):
    """拉取统计文件（内存 10 分钟 + 本地缓存兜底）。"""
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < _TTL:
        return _CACHE["data"]
    data = None
    url = _url()
    if url:
        try:
            req = urllib.request.Request(
                url, headers={"Cache-Control": "no-cache",
                              "User-Agent": "SeerPeakClient/%s" %
                                            getattr(CP, "VERSION", "?")})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read(500000).decode("utf-8", "replace"))
        except Exception:              # noqa: BLE001
            data = None
    if not isinstance(data, dict):
        try:
            data = json.load(open(_CACHE_FILE, encoding="utf-8"))
        except Exception:              # noqa: BLE001
            data = None
    if isinstance(data, dict):
        _CACHE["data"] = data
        _CACHE["ts"] = now
        try:
            os.makedirs(os.path.dirname(_CACHE_FILE), exist_ok=True)
            json.dump(data, open(_CACHE_FILE, "w", encoding="utf-8"),
                      ensure_ascii=False)
        except OSError:
            pass
    return data


def get_stats(code):
    """返回指定推广码的统计 dict；失败返回 None。"""
    code = str(code or "").strip().upper()
    if not code:
        return None
    d = fetch()
    if not isinstance(d, dict):
        return None
    codes = d.get("codes") or {}
    item = codes.get(code)
    if not isinstance(item, dict):
        # 该推广码还没有绑定用户：显示 0 人，而不是“同步中”
        if isinstance(codes, dict):
            item = {"bound": 0, "qualified": 0, "direct": 0,
                    "l2": 0, "l3": 0, "week_new": 0,
                    "pending": 0, "last": ""}
        else:
            return None
    item = dict(item)
    item["min_3v3"] = int(d.get("min_3v3") or 3)
    item["min_6v6"] = int(d.get("min_6v6") or 2)
    item["updated"] = str(d.get("updated") or "")
    return item
