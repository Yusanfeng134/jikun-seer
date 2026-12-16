"""进程守护：启动 sanfeng 客户端并在崩溃退出后自动重启。

用法：
    python supervisor.py            # 前台（可最小化）
停止：创建 C:\\pktcap\\sanfeng_stop.flag 或结束本进程
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
GUI = os.path.join(HERE, "sanfeng_gui.py")
PY = r"C:\pvp-train\venv\Scripts\python.exe"
LOG = r"C:\pktcap\supervisor.log"
STOP = r"C:\pktcap\sanfeng_stop.flag"
BACKOFF = [5, 10, 30, 60, 120]


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def main():
    if os.path.exists(STOP):
        try:
            os.remove(STOP)
        except OSError:
            pass
    log("=== supervisor 启动 ===")
    fails = 0
    while True:
        if os.path.exists(STOP):
            log("检测到停止标记，退出守护")
            return 0
        log("启动客户端…")
        try:
            p = subprocess.Popen([PY, GUI], cwd=HERE,
                                 stdout=open(r"C:\pktcap\sanfeng_out.log", "a",
                                             encoding="utf-8", errors="replace"),
                                 stderr=open(r"C:\pktcap\sanfeng_err.log", "a",
                                             encoding="utf-8", errors="replace"))
        except Exception as e:                       # noqa: BLE001
            log("启动失败: %s" % e)
            time.sleep(10)
            continue
        started = time.time()
        try:
            code = p.wait()
        except KeyboardInterrupt:
            log("用户中断，结束客户端")
            try:
                p.terminate()
            except Exception:                        # noqa: BLE001
                pass
            return 0
        lived = time.time() - started
        log("客户端退出，code=%s，存活 %.0f 秒" % (code, lived))
        if os.path.exists(STOP):
            log("检测到停止标记，退出守护")
            return 0
        if lived > 300:
            fails = 0
        delay = BACKOFF[min(fails, len(BACKOFF) - 1)]
        fails += 1
        log("%d 秒后重启（连续异常 %d 次）" % (delay, fails))
        t_end = time.time() + delay
        while time.time() < t_end:
            if os.path.exists(STOP):
                log("检测到停止标记，退出守护")
                return 0
            time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
