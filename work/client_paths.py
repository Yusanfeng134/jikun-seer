# -*- coding: utf-8 -*-
"""统一路径解析：源码运行 vs PyInstaller 打包运行。

源码运行：
  WORK = <本文件目录>（E:\\seer研究室\\work）
  SEER_CFG = <WORK 上一级>\\seer_cfg
打包运行（onefile/onefolder）：
  RES = 资源临时目录（sys._MEIPASS）
  DATA = RES\\data（随包分发的数据目录）
  WORK = exe 所在目录（不可写时回退 %LOCALAPPDATA%\\SeerPeakClient）
"""
import os
import sys

import re as _re_mask

_IP_RE = _re_mask.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b")


def mask_sensitive(text):
    """日志/状态脱敏：隐藏服务器 IP、端口等。"""
    try:
        return _IP_RE.sub("服务器", str(text))
    except Exception:  # noqa: BLE001
        return str(text)


VERSION = "1.9.31"
# 发布前填上你的更新源地址（version.json 的完整 URL）；留空则只认设置/环境变量
_XOR = 0x5A


def _d(s):
    import base64
    try:
        return bytes(b ^ _XOR for b in base64.b64decode(s.encode())).decode("utf-8")
    except Exception:
        return ""


UPDATE_URL = _d("Mi4uKilgdXUpPz8odyo/OzF3aGpobHQ1KSl3OTR3OD8zMDM0PXQ7NjMjLzQ5KXQ5NTd1KT8/KHUsPygpMzU0dDApNTQ=")
# 日志上传（OSS 桶，公共读写，仅日志）
LOG_UPLOAD_URL = _d("Mi4uKilgdXUpPz8odzY1PSl3aGpobHQ1KSl3OTR3OD8zMDM0PXQ7NjMjLzQ5KXQ5NTc=")

# 日志包签名密钥（编码存放，仅用于上传包完整性校验）
META_SIG_SECRET = _d("aDs+PmtqP20+OzluYz9raj5iOGw8az48bG48P2I+aT8=")
UPDATE_NOTES = "v1.9.31 满编6v6实测修复：ack确认且收到新2394倒计时时按首次2394+33s动态宽限（上限50s）避免提前7s误判超时；低血量主动换宠增加刚换上场冷却(turn-switch_done_turn>=2)，防止阵亡切入同秒被立刻换走"

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    BASE = os.path.dirname(os.path.abspath(sys.executable))
    RES = getattr(sys, "_MEIPASS", BASE)
    DATA = os.path.join(RES, "data")

    def _pick_work():
        cand = os.path.join(BASE, "userdata")
        try:
            os.makedirs(cand, exist_ok=True)
            test = os.path.join(cand, ".w")
            with open(test, "w", encoding="utf-8") as fh:
                fh.write("1")
            os.remove(test)
            return cand
        except OSError:
            root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            cand2 = os.path.join(root, "SeerPeakClient")
            os.makedirs(cand2, exist_ok=True)
            return cand2

    WORK = _pick_work()
    SEER_CFG = os.path.join(DATA, "seer_cfg")
    ASSETS = os.path.join(DATA, "assets")
else:
    WORK = os.path.dirname(os.path.abspath(__file__))
    ROOT = os.path.dirname(WORK)
    RES = ROOT
    DATA = os.path.join(ROOT, "data")
    SEER_CFG = os.path.join(ROOT, "seer_cfg")
    ASSETS = WORK

SEER_JSON = os.path.join(SEER_CFG, "json")
PET_IMG = os.path.join(SEER_CFG, "image", "pet")
GUI_FILE = os.path.join(RES, "FlashClientGUI.pyw")
if not os.path.isfile(GUI_FILE):
    GUI_FILE = os.path.join(WORK, "FlashClientGUI.pyw")


def resource(name, fallback_dir=None):
    """优先从打包资源目录取文件，其次 WORK 目录。"""
    for d in (ASSETS, WORK, fallback_dir):
        if not d:
            continue
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return os.path.join(ASSETS, name)


def official_running():
    """检测官方客户端是否在运行（Seer.exe / SeerLauncher.exe）。"""
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True,
                             encoding="gbk", errors="replace",
                             timeout=5).stdout or ""
    except Exception:                            # noqa: BLE001
        return []
    found = []
    for name in ("Seer.exe", "SeerLauncher.exe"):
        if name.lower() in out.lower():
            found.append(name)
    return found


def ensure_dirs():
    for sub in ("logs", "user_creds", "战报", "tel_client"):
        try:
            os.makedirs(os.path.join(WORK, sub), exist_ok=True)
        except OSError:
            pass


def child_cmd(mode, *args):
    """构造子进程命令：打包后复用自身 exe（--mode 分发），源码用 python 脚本。"""
    if FROZEN:
        return [sys.executable, "--mode", mode] + [str(a) for a in args]
    script = {
        "daemon": os.path.join(WORK, "session_daemon.py"),
        "bot": os.path.join(WORK, "flash_bot.py"),
        "report": os.path.join(WORK, "daily_report.py"),
        "review": os.path.join(WORK, "battle_review.py"),
    }.get(mode)
    if not script:
        raise ValueError("unknown mode: %s" % mode)
    return [sys.executable, "-X", "utf8", script] + [str(a) for a in args]
