"""运行配置：出招间隔/拟人化/休息/大厅停留 等，可在管理后台编辑。"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import paths  # noqa: E402

CFG = os.path.join(paths.CAPTURE, "runtime_cfg.json")

DEFAULTS = {
    "interval_ms": 150,        # 基础出招间隔
    "jitter": 0.35,            # 抖动比例
    "long_pause_p": 0.12,      # 偶发长停顿概率
    "long_pause_min": 300,     # 长停顿下限 ms
    "long_pause_max": 900,     # 长停顿上限 ms
    "lobby_wait": 30,          # 登录后大厅停留秒数
    "rest_every": 12,          # 每 N 局休息
    "rest_minutes": 5,         # 休息分钟
    "auto_rest": True,
    "pkg_3v3": "",             # 默认 3v3 方案（空=自动）
    "pkg_6v6": "",
    "max_login_retries": 5,    # 登录失败重试上限
    "login_backoff_max": 120,  # 登录退避上限秒
    "queue_timeout_sec": 420,  # 排队超时自动重连（秒）
    "match_resend_sec": 60,    # 排队中补发 45139 的间隔（秒）
    "init_mode": "slim",       # 初始化序列：slim=精简18帧 / real=本号实体查询版
    "init_rounds": 12,         # real 模式下实体查询重复轮数（逼近官方 ~361 次）
    "queue_keepalive": False,  # 排队期持续发只读帧（模拟官方在45137后的活跃行为）
    "queue_keepalive_sec": 3,  # 排队保活帧间隔（秒）
    "match_burst": 0,          # 进队后立即补发 45139 的次数（实验）
    "queue_ka_burst": 3,       # 保活每拍发多少帧（官方约每1-2秒一批）
    "map_ack": False,          # 收到 S2C 2001 时回 ACK（旧结论有bug，已修正待测）
    "enter_burst": False,      # 进队瞬间复刻官方 45139 后的首屏连发（21帧）
    "full_init": False,        # 登录后重放完整初始化序列（实验）
}

_cache = {"ts": 0, "data": None}


def load(force=False) -> dict:
    now = __import__("time").time()
    if not force and _cache["data"] is not None and now - _cache["ts"] < 5:
        return _cache["data"]
    data = dict(DEFAULTS)
    try:
        if os.path.exists(CFG):
            with open(CFG, encoding="utf-8") as fh:
                data.update(json.load(fh) or {})
    except Exception:                                # noqa: BLE001
        pass
    _cache.update(ts=now, data=data)
    return data


def save(patch: dict) -> dict:
    data = load(force=True)
    for k, v in (patch or {}).items():
        if k in DEFAULTS:
            try:
                data[k] = type(DEFAULTS[k])(v) if not isinstance(DEFAULTS[k], bool) else bool(v)
            except Exception:                        # noqa: BLE001
                pass
    try:
        os.makedirs(os.path.dirname(CFG), exist_ok=True)
        with open(CFG, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:                                # noqa: BLE001
        pass
    _cache.update(ts=0, data=data)
    return data


if __name__ == "__main__":
    print(json.dumps(load(force=True), ensure_ascii=False, indent=1))
