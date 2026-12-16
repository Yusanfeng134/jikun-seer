"""远程控制通道：管理后台 ↔ 对战进程。

后台写 control.json，runner 轮询读取；runner 写状态回 ack。
"""

from __future__ import annotations

import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import paths  # noqa: E402

CTRL = os.path.join(paths.PKTCAP, "control.json")


def send(action: str, note: str = "") -> dict:
    """后台调用：下发命令。"""
    data = {"action": action, "ts": time.time(), "note": note,
            "seq": int(time.time() * 1000)}
    try:
        os.makedirs(os.path.dirname(CTRL), exist_ok=True)
        tmp = CTRL + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, CTRL)
    except Exception:                                # noqa: BLE001
        pass
    return data


def read() -> dict:
    try:
        with open(CTRL, encoding="utf-8") as fh:
            return json.load(fh) or {}
    except Exception:                                # noqa: BLE001
        return {}


def peek(seen_seq: int) -> dict:
    """runner 调用：取未处理的新命令。"""
    d = read()
    if int(d.get("seq") or 0) > seen_seq:
        return d
    return {}
