r"""统一路径解析：源码运行 vs 打包(exe)运行。

打包后：
    <exe目录>\sanfeng.exe
    <exe目录>\data\seer_cfg\...
    <exe目录>\data\capture\...
    <exe目录>\data\runtime\...
源码运行：
    seer_cfg -> E:\seer研究室\seer_cfg
    capture  -> <工作区>\capture
    运行时产物 -> C:\pktcap
"""

from __future__ import annotations

import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    BASE = os.path.dirname(os.path.abspath(sys.executable))
    DATA = os.path.join(BASE, "data")
else:
    BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    DATA = os.path.dirname(BASE)             # E:\seer研究室
    if not os.path.isdir(os.path.join(DATA, "seer_cfg")):
        DATA = BASE

SEER_CFG = os.path.join(DATA, "seer_cfg")
PEAK_ROOT = os.path.join(SEER_CFG, "Peak")
PET_IMG = os.path.join(SEER_CFG, "image", "pet")

if FROZEN:
    CAPTURE = os.path.join(DATA, "capture")
    PKTCAP = os.path.join(DATA, "runtime")
else:
    _ws_capture = os.path.join(BASE, "capture")
    CAPTURE = _ws_capture if os.path.isdir(_ws_capture) else os.path.join(DATA, "capture")
    PKTCAP = r"C:\pktcap"

RUNTIME = PKTCAP
LOGS = os.path.join(PKTCAP, "logs") if FROZEN else PKTCAP
TMP = os.path.join(PKTCAP, "tmp") if FROZEN else PKTCAP


def ensure_dirs():
    for d in (CAPTURE, RUNTIME, LOGS, TMP):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass


def runtime_file(name: str) -> str:
    """运行时数据文件（prejoin_seq.json / login 模板 / 日志等）。"""
    try:
        os.makedirs(PKTCAP, exist_ok=True)
    except OSError:
        pass
    return os.path.join(PKTCAP, name)


if __name__ == "__main__":
    for k in ("BASE", "DATA", "SEER_CFG", "PEAK_ROOT", "CAPTURE", "PKTCAP"):
        print(k, "=", globals()[k])
