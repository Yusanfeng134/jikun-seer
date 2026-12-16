# -*- coding: utf-8 -*-
"""管理后台守护进程（Windows）。

- 每 20 秒检查后台 API http://127.0.0.1:8765/api/admin/overview 与新版管理后台 http://127.0.0.1:3300/
- 不可用则自动拉起 admin_server.py / Next.js 生产服务
- 单实例：admin_watchdog.lock 防止重复启动
- 自身日志：admin_watchdog.log（>1MB 自动轮转）
"""
import ctypes
import os
import socket
import subprocess
import sys
import time
import urllib.request

WORK = os.path.dirname(os.path.abspath(__file__))
ADMIN = os.path.join(WORK, "admin_server.py")
RUN_LOG = os.path.join(WORK, "admin_run.log")
WD_LOG = os.path.join(WORK, "admin_watchdog.log")
LOCK = os.path.join(WORK, "admin_watchdog.lock")
PY = r"C:\py312\python.exe"
URL = "http://127.0.0.1:8765/api/admin/overview"
INTERVAL = 20

NEXT_DIR = os.path.join(WORK, "admin_ui")
NEXT_URL = "http://127.0.0.1:3300/"
NEXT_LOG = os.path.join(WORK, "admin_ui_server.log")
NODE = r"C:\Program Files\nodejs\node.exe"


def _log(msg):
    try:
        if os.path.isfile(WD_LOG) and os.path.getsize(WD_LOG) > 1024 * 1024:
            try:
                os.replace(WD_LOG, WD_LOG + ".1")
            except OSError:
                pass
        with open(WD_LOG, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return code.value == 259
            return False
        finally:
            k32.CloseHandle(h)
    except Exception:                          # noqa: BLE001
        return False


def _claim_lock():
    try:
        if os.path.isfile(LOCK):
            old = open(LOCK, encoding="utf-8").read().strip()
            if old.isdigit() and _pid_alive(int(old)) and int(old) != os.getpid():
                _log("已有守护进程 pid=%s，退出" % old)
                return False
    except OSError:
        pass
    try:
        with open(LOCK, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
    except OSError:
        pass
    return True


def _port_open(port, host="127.0.0.1", timeout=2.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _http_ok(url, port):
    if not _port_open(port):
        return False
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            r.read(512)
        return True
    except Exception:                          # noqa: BLE001
        return _port_open(port)


def _start_admin():
    try:
        log = open(RUN_LOG, "a", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.Popen(
            [PY, "-X", "utf8", "-u", ADMIN],
            cwd=WORK, stdout=log, stderr=log, creationflags=flags)
        _log("已启动 admin_server pid=%s" % p.pid)
        return p
    except Exception as e:                     # noqa: BLE001
        _log("启动 admin_server 失败：%r" % (e,))
        return None


def _start_next():
    if not os.path.isdir(os.path.join(NEXT_DIR, "node_modules")):
        _log("Square UI 目录/node_modules 不存在，跳过")
        return None
    try:
        log = open(NEXT_LOG, "a", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.Popen(
            [NODE, os.path.join("node_modules", "next", "dist", "bin", "next"),
             "start", "-p", "3300"],
            cwd=NEXT_DIR, stdout=log, stderr=log, creationflags=flags)
        _log("已启动 Square UI(Next.js) pid=%s" % p.pid)
        return p
    except Exception as e:                     # noqa: BLE001
        _log("启动 Square UI 失败：%r" % (e,))
        return None


def main():
    if not _claim_lock():
        return 0
    _log("守护进程启动 pid=%s，间隔 %ds（旧后台 + Square UI）"
         % (os.getpid(), INTERVAL))
    while True:
        try:
            if not _http_ok(URL, 8765):
                _log("检测到旧后台不可用，尝试拉起…")
                p = _start_admin()
                if p is not None:
                    for _ in range(15):
                        time.sleep(2)
                        if _http_ok(URL, 8765):
                            _log("旧后台已恢复 pid=%s" % p.pid)
                            break
                    else:
                        _log("旧后台拉起后仍未就绪，下轮继续重试")
            if not _http_ok(NEXT_URL, 3300):
                _log("检测到 Square UI 不可用，尝试拉起…")
                p = _start_next()
                if p is not None:
                    for _ in range(20):
                        time.sleep(2)
                        if _http_ok(NEXT_URL, 3300):
                            _log("Square UI 已恢复 pid=%s" % p.pid)
                            break
                    else:
                        _log("Square UI 拉起后仍未就绪，下轮继续重试")
            try:
                with open(LOCK, "w", encoding="utf-8") as fh:
                    fh.write(str(os.getpid()))
            except OSError:
                pass
        except Exception as e:                 # noqa: BLE001
            _log("守护循环异常：%r" % (e,))
        time.sleep(INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
