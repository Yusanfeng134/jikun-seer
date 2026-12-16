# -*- coding: utf-8 -*-
"""统一埋点模块 v2：结构化事件记录，服务客户端优化与脚本开发。

设计目标（2026-11-24 更新）：
    1. 埋点 = 可分析的结构化事件，不是 print；
    2. 统一格式 JSONL（一行一事件）：{session, ts, stage, event, level, data}；
    3. 写入失败 / 目录不可建 / 数据不可序列化时 **绝不向业务抛异常**；
    4. 输出目录可用环境变量 SEER_TEL_DIR 覆盖（离线自检写 workspace 用）。

用法：
    from telemetry import open_tel
    tel = open_tel("peak_poll")            # 建不了会话会自动降级为 NullTel
    with tel.stage("login"):               # 自动计时 + 成败
        ...
    tel.event("login", "gateway_list", bytes=485, ok=True)
    tel.snapshot({"turn": 1, "hp": 800})   # 游戏状态快照（脚本开发）
    tel.decision({"my_hp": 800, "opp_hp": 600}, {"skill": 2405}, "hp_advantage")
    tel.cmd_sent(45137, body_hex="0c535754015000", size=22)
    tel.cmd_recv(45139, size=22)           # 自动配对上一条 cmd_sent 算延迟
    tel.poll_tick("45137", actual_ms=186.0, target_ms=185.0)   # DEBUG 级
    tel.key_quality(off=2, known=8, decoded=29, total=30)
    tel.banned_suspect("no_reply_after_45137", size=0)
    tel.match_start(mode=2, opp_uid=0x24F9D293)
    tel.match_end("win", rounds=8, duration_s=23.4)
    tel.close()                            # 写 session_end + 汇总

输出：
    C:\\pktcap\\telemetry\\session_<时间>_<名>_<pid>.jsonl
    （可用构造函数 out_dir= 或环境变量 SEER_TEL_DIR 覆盖）

事件级别：INFO（默认，落盘 + 控制台）/ DEBUG（SEER_TEL_LEVEL=DEBUG 才落盘）/ ERROR。
"""
from __future__ import annotations

import json
import os
import time

# 事件级别
INFO = "INFO"
DEBUG = "DEBUG"
ERROR = "ERROR"

# 默认输出目录（可用环境变量覆盖，便于离线自检 / 打包环境重定向）
OUT_DIR = os.environ.get("SEER_TEL_DIR") or r"C:\pktcap\telemetry"

# 是否把 INFO/ERROR 事件同步打到控制台（默认开；客户端里有自己的 log() 时可关）
_CONSOLE_DEFAULT = os.environ.get("SEER_TEL_CONSOLE", "1").lower() not in ("0", "false", "no", "off")


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _norm(obj):
    """把 bytes / 集合 / 其他不可序列化对象统一变成 JSON 友好值。"""
    if isinstance(obj, bytes):
        return obj.hex()
    if isinstance(obj, bytearray):
        return bytes(obj).hex()
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if isinstance(obj, dict):
        return {str(k): _norm(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_norm(v) for v in obj]
    return str(obj)


class NullTel:
    """空埋点器：telemetry 不可用时降级，所有接口都是无操作。"""

    enabled = False
    path = ""
    session_id = ""
    level = INFO

    def __init__(self, *args, **kwargs):
        self.counts = {}

    # ---- 基础 ----
    def event(self, *args, **kwargs):
        return None

    def debug(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None

    def stage(self, name):
        return _NullStage()

    def snapshot(self, *args, **kwargs):
        return None

    def decision(self, *args, **kwargs):
        return None

    def cmd_sent(self, *args, **kwargs):
        return None

    def cmd_recv(self, *args, **kwargs):
        return None

    def poll_tick(self, *args, **kwargs):
        return None

    def key_quality(self, *args, **kwargs):
        return None

    def banned_suspect(self, *args, **kwargs):
        return None

    def match_start(self, *args, **kwargs):
        return None

    def match_end(self, *args, **kwargs):
        return None

    # ---- 收尾 ----
    def flush(self):
        return None

    def summary(self):
        return {"duration_s": 0, "events": {}}

    def close(self):
        return None


class _NullStage:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class Tel:
    """会话级埋点器：所有事件写入 JSONL，可回放/统计。"""

    enabled = True

    def __init__(self, session: str = "default", level: str = INFO,
                 console: bool | None = None, out_dir: str | None = None,
                 enabled: bool = True):
        self.session = session
        self.level = level
        self.console = _CONSOLE_DEFAULT if console is None else bool(console)
        self.enabled = bool(enabled)
        self.counts: dict[str, int] = {}
        self._pending: dict[int, dict] = {}
        self._closed = False
        self._summarized = False
        self.t0 = time.time()
        self.session_id = "%s_%s_%s" % (
            time.strftime("%Y%m%d_%H%M%S"), session, os.getpid())
        self.path = ""
        self._f = None
        if not self.enabled:
            return
        dir_ = out_dir or OUT_DIR
        try:
            os.makedirs(dir_, exist_ok=True)
            self.path = os.path.join(dir_, "session_%s.jsonl" % self.session_id)
            self._f = open(self.path, "a", encoding="utf-8")
        except OSError:
            # 目录不可写 / 打开失败：降级为无操作，绝不拖垮业务
            self.enabled = False
            self._f = None
            return
        self.event("sys", "session_start", session=session,
                   pid=os.getpid(), level=self.level)

    # ---------------------------------------------------------------- 基础记录
    def event(self, stage: str, event: str, level: str = INFO, **data):
        if not self.enabled or self._closed:
            return
        if level == DEBUG and self.level != DEBUG:
            return
        key = "%s.%s" % (stage, event)
        try:
            rec = {
                "ts": round(time.time() - self.t0, 4),
                "session": self.session_id,
                "stage": stage,
                "event": event,
                "level": level,
            }
            if data:
                rec["data"] = _norm(data)
            if self._f is not None:
                self._f.write(json.dumps(rec, ensure_ascii=False, default=_norm) + "\n")
                self._f.flush()
            self.counts[key] = self.counts.get(key, 0) + 1
            if self.console and level in (INFO, ERROR):
                tag = "!" if level == ERROR else "."
                msg = " ".join("%s=%s" % (k, v) for k, v in data.items()) if data else ""
                print("[%s] %s %s %s" % (time.strftime("%H:%M:%S"), tag, key, msg),
                      flush=True)
        except Exception:                         # noqa: BLE001 - 埋点永不抛
            pass

    def debug(self, stage: str, event: str, **data):
        self.event(stage, event, DEBUG, **data)

    def error(self, stage: str, event: str, **data):
        self.event(stage, event, ERROR, **data)

    # ---------------------------------------------------------------- 阶段计时
    def stage(self, name: str):
        return _Stage(self, name)

    # ---------------------------------------------------------------- 游戏状态/决策
    def snapshot(self, state: dict, **extra):
        """游戏状态快照（脚本开发的决策输入）。"""
        payload = dict(state or {})
        payload.update(extra)
        self.event("state", "snapshot", **payload)

    def decision(self, inputs: dict, outputs: dict, rule: str = ""):
        """决策记录：输入 → 输出 → 规则（脚本复盘用）。"""
        self.event("script", "decision", inputs=inputs or {},
                   outputs=outputs or {}, rule=rule)

    # ---------------------------------------------------------------- 网络配对
    def cmd_sent(self, cmd: int, body_hex: str = "", size: int = 0):
        self._pending[int(cmd)] = {"t": time.time(), "size": int(size or 0)}
        self.event("net", "cmd_sent", cmd=int(cmd),
                   body_hex=str(body_hex or "")[:60], size=int(size or 0))

    def cmd_recv(self, cmd: int, size: int = 0, latency_ms: float | None = None,
                 **extra):
        lat = latency_ms
        p = self._pending.pop(int(cmd), None)
        if lat is None and p is not None:
            lat = round((time.time() - p["t"]) * 1000.0, 1)
        self.event("net", "cmd_recv", cmd=int(cmd), size=int(size or 0),
                   latency_ms=lat, **extra)

    # ---------------------------------------------------------------- 专用埋点
    def poll_tick(self, name: str, actual_ms: float, target_ms: float):
        """轮询偏差埋点（DEBUG）：实际间隔 vs 目标间隔。"""
        self.debug("poll", "tick", name=name,
                   actual_ms=round(actual_ms, 1), target_ms=target_ms,
                   jitter_ms=round(actual_ms - target_ms, 1))

    def key_quality(self, off: int, known: int, decoded: int, total: int,
                    elapsed_ms: float | None = None):
        """密钥恢复质量埋点。"""
        data = dict(off=int(off), known_bytes=int(known),
                    decoded=int(decoded), total=int(total),
                    rate=round(decoded / total, 3) if total else 0)
        if elapsed_ms is not None:
            data["elapsed_ms"] = round(elapsed_ms, 1)
        self.event("key", "recover", **data)

    def banned_suspect(self, reason: str, size: int = 0, **extra):
        """禁赛 / 被限制 / 早期断线等风险埋点（ERROR 级，便于告警）。"""
        self.event("guard", "banned_suspect", ERROR, reason=reason,
                   size=int(size or 0), **extra)

    def match_start(self, **info):
        self.event("match", "start", **info)

    def match_end(self, result: str = "", rounds: int = 0,
                  duration_s: float | None = None, **extra):
        data = dict(result=result, rounds=int(rounds or 0))
        if duration_s is not None:
            data["duration_s"] = round(float(duration_s), 2)
        data.update(extra)
        self.event("match", "end", **data)

    # ---------------------------------------------------------------- 收尾
    def flush(self):
        try:
            if self._f is not None:
                self._f.flush()
        except Exception:                         # noqa: BLE001
            pass

    def summary(self) -> dict:
        dur = round(time.time() - self.t0, 2)
        out = {"duration_s": dur, "events": dict(self.counts), "path": self.path}
        if not self._summarized:
            self._summarized = True
            self.event("sys", "session_end", duration_s=dur, events=dict(self.counts))
        return out

    def close(self):
        if self._closed:
            return
        try:
            self.summary()
        except Exception:                         # noqa: BLE001
            pass
        self._closed = True
        try:
            if self._f is not None:
                self._f.close()
        except Exception:                         # noqa: BLE001
            pass


class _Stage:
    """with tel.stage("login"): ... 自动计时并记录成败。"""

    def __init__(self, tel: Tel, name: str):
        self.tel = tel
        self.name = name
        self.t = 0.0

    def __enter__(self):
        self.t = time.time()
        return self

    def __exit__(self, exc_type, exc, tb):
        dur = round((time.time() - self.t) * 1000.0, 1)
        if exc_type is not None:
            self.tel.error(self.name, "stage_fail", duration_ms=dur,
                           error=str(exc)[:300])
            return False
        self.tel.event(self.name, "stage_ok", duration_ms=dur)
        return False


# ---------------------------------------------------------------- 便捷入口
def open_tel(session: str = "default", level: str = INFO,
             console: bool | None = None, out_dir: str | None = None) -> Tel:
    """安全创建埋点器：任何异常都降级为 NullTel。"""
    try:
        return Tel(session=session, level=level, console=console, out_dir=out_dir)
    except Exception:                             # noqa: BLE001
        return NullTel()


# 全局单例（可选）
_default: Tel | NullTel | None = None


def init(session="default", level=INFO) -> Tel:
    global _default
    _default = open_tel(session, level)
    return _default


def tel() -> Tel:
    global _default
    if _default is None:
        _default = open_tel("default")
    return _default
