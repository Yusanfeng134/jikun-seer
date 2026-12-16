# -*- coding: utf-8 -*-
"""实战验证 v1.0.1：直接驱动打包版 daemon（--mode daemon），
登录 119049465 → 持续连打 → 打满 N 局或超时后停止，全过程写日志。

用法: python live_test.py [局数] [总秒数]
"""
import json
import os
import subprocess
import sys
import threading
import time

WORK = r"E:\seer研究室\work"
EXE = r"E:\seer研究室\work\dist\SeerPeakClient\SeerPeakClient.exe"
LOG = os.environ.get("FLASH_TEST_LOG") or r"E:\seer研究室\work\live_test_v101.log"
UID = int(sys.argv[3]) if len(sys.argv) > 3 else 119049465
TARGET_ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
MAX_SECONDS = int(sys.argv[2]) if len(sys.argv) > 2 else 600

fh = open(LOG, "w", encoding="utf-8")
lock = threading.Lock()
state = {"online": False, "done": 0, "error": False, "stop_sent": False,
         "quit": False, "last": ""}


def wline(line):
    with lock:
        fh.write(line + "\n")
        fh.flush()
    state["last"] = line


def send(proc, obj):
    try:
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass


def reader(proc):
    for raw in proc.stdout:
        line = raw.rstrip("\n")
        ts = time.strftime("%H:%M:%S")
        wline("[%s] %s" % (ts, line))
        if "@@EVT@@" not in line:
            continue
        try:
            ev = json.loads(line.split("@@EVT@@", 1)[1])
        except Exception:  # noqa: BLE001
            continue
        t = ev.get("type")
        if t == "status":
            st = ev.get("state")
            if st == "online":
                state["online"] = True
            if st == "error":
                state["error"] = True
        elif t == "log":
            msg = ev.get("line") or ""
            if "局结果" in msg:
                state["done"] += 1
            if ("匹配被服务器拒绝" in msg or "停止连打" in msg
                    or "账号在其它地方" in msg or "顶号" in msg):
                state["error"] = True
        elif t == "roster":
            wline("ROSTER_EVT " + json.dumps(ev, ensure_ascii=False)[:600])


def main():
    if os.environ.get("FLASH_TEST_SOURCE") == "1":
        _cmd = [sys.executable, "-X", "utf8", "-u", os.path.join(WORK, "session_daemon.py")]
    else:
        _cmd = [EXE, "--mode", "daemon"]
    proc = subprocess.Popen(
        _cmd, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1)
    th = threading.Thread(target=reader, args=(proc,), daemon=True)
    th.start()
    time.sleep(2)
    _mode = int(os.environ.get("FLASH_MODE", "1") or 1)
    _field = int(os.environ.get("FLASH_FIELD", "1") or 1)
    send(proc, {"cmd": "login", "uid": UID, "mode": _mode, "field": _field})
    t0 = time.time()
    while time.time() - t0 < 90:
        if state["online"] and state["done"] == 0:
            break
        if state["error"]:
            break
        time.sleep(0.5)
    if not state["online"]:
        wline("!! 登录失败，终止")
        send(proc, {"cmd": "quit"})
        return 1
    wline("== 登录成功，开始连打 ==")
    time.sleep(1)
    _maxsec = 480 if _mode == 2 else 240
    send(proc, {"cmd": "start", "rounds": 0, "daily_max": 150,
                "max_battle_sec": _maxsec})
    t0 = time.time()
    while time.time() - t0 < MAX_SECONDS:
        if state["done"] >= TARGET_ROUNDS:
            break
        if state["error"]:
            wline("!! 检测到终止条件，准备停止")
            break
        time.sleep(1)
    wline("== 发送停止请求（打完当前局停止）==")
    send(proc, {"cmd": "stop"})
    t1 = time.time()
    while time.time() - t1 < 180:
        if state["last"] and "已停止" in state["last"]:
            break
        time.sleep(1)
    wline("== 发送退出 ==")
    send(proc, {"cmd": "quit"})
    time.sleep(2)
    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    wline("== finished rounds=%d error=%s ==" % (state["done"], state["error"]))
    return 0


if __name__ == "__main__":
    rc = main()
    sys.exit(rc)
