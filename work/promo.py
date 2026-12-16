# -*- coding: utf-8 -*-
"""客户端：读取后台发布的 seer/promo.json（小红书等自媒体入口）。"""
import json
import time

import client_paths as CP

_CACHE = {"ts": 0.0, "data": None}


def _url():
    import os
    u = str(os.environ.get("FLASH_PROMO_URL") or "").strip()
    if u:
        return u
    base = str(getattr(CP, "UPDATE_URL", "") or "").strip()
    if "/" in base:
        return base.rsplit("/", 1)[0] + "/promo.json"
    return ""


def get(timeout=6.0):
    """返回 {xhs_name, xhs_url, updated}；失败时返回缓存或空 dict。"""
    global _CACHE
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < 600:
        return _CACHE["data"]
    url = _url()
    if not url:
        return {}
    try:
        import urllib.request
        req = urllib.request.Request(
            url, headers={"Cache-Control": "no-cache",
                          "User-Agent": "SeerPeakClient/%s" %
                          getattr(CP, "VERSION", "?")})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(200000).decode("utf-8", "replace"))
        if not isinstance(data, dict):
            return {}
        _CACHE = {"ts": now, "data": data}
        return data
    except Exception:                  # noqa: BLE001
        return _CACHE["data"] or {}
