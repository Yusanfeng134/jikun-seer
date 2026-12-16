# -*- coding: utf-8 -*-
"""启动崩溃熔断（v1.6.8）。

940 事故：分发包缺少 seerproto.battle_fsm，客户端启动即崩，
但被反复重试 72 次，期间产生零动作对局并被封 4 天。

规则：
- 启动/会话进程异常时记录一条失败；
- 10 分钟内异常 >=2 次 → 熔断，停止再次启动，提示重新下载完整包；
- 登录成功/正常进入会话后清除记录。
"""
import json
import os
import time

import client_paths as CP

_PATH = os.path.join(str(CP.WORK), "startup_fail.json")
_WINDOW = 10 * 60
_LIMIT = 2


def _load():
    try:
        d = json.load(open(_PATH, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:                  # noqa: BLE001
        return {}


def _save(d):
    try:
        os.makedirs(os.path.dirname(_PATH), exist_ok=True)
        with open(_PATH, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
    except Exception:                  # noqa: BLE001
        pass


def _recent(d):
    now = time.time()
    items = []
    for it in (d.get("fails") or []):
        try:
            ts = float(it.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if now - ts <= _WINDOW:
            items.append(it)
    return items


def should_stop():
    """10 分钟内异常 >=2 次 → True。"""
    return len(_recent(_load())) >= _LIMIT


def note_failure(reason=""):
    d = _load()
    items = _recent(d)
    items.append({"ts": time.time(),
                  "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "reason": str(reason or "")[:2000]})
    d["fails"] = items[-10:]
    d["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _save(d)
    return should_stop()


def clear():
    try:
        if os.path.isfile(_PATH):
            os.remove(_PATH)
    except OSError:
        pass


def message():
    d = _load()
    n = len(_recent(d))
    return ("检测到客户端连续启动失败（10 分钟内 %d 次），已停止自动重试。\n\n"
            "常见原因：安装包不完整（缺少 seerproto.battle_fsm 等模块）。\n"
            "请删除整个客户端文件夹，重新下载完整包后再试。\n\n"
            "如确认是误报：删除 userdata/startup_fail.json 后重新打开客户端。"
            % n)
