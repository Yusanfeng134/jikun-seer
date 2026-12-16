# -*- coding: utf-8 -*-
"""源码模式测试单账号：登录→开始（含频率等待）→观察进巅峰/匹配结果。

用法: python test_one_source.py <uid> [总秒数]
"""
import json
import subprocess
import sys
import threading
import time

WORK = r"E:\seer研究室\work"
UID = int(sys.argv[1]) if len(sys.argv) > 1 else 916411792
MAX_SECONDS = int(sys.argv[2]) if len(sys.argv) > 2 else 300
LOG = r"E:\seer研究室\work\one_source_test.log"

fh = open(LOG, "w", encoding="utf-8")
st = {"online": False, "error": False, "done": 0, "msgs": [], "events": []}


def w(line):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), line)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def reader(proc):
    for raw in proc.stdout:
        line = raw.rstrip("\n")
        if "@@EVT@@" not in line:
            continue
        try:
            ev = json.loads(line.split("@@EVT@@", 1)[1])
        except Exception:  # noqa: BLE001
            continue
        t = ev.get("type")
        if t == "status":
            s = ev.get("state")
            if s == "online":
                st["online"] = True
            if s == "error":
                st["error"] = True
            st["events"].append("status:%s %s" % (s, ev.get("msg")))
        elif t == "log":
            m = ev.get("line") or ""
            if any(k in m for k in ("登录成功", "频率限制", "进巅峰", "45137", "45139",
                                    "匹配", "禁赛", "局结果", "等待")):
                st["msgs"].append(m)
                w("  " + m[:210])
            if "局结果" in m:
                st["done"] += 1


def main():
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-u",
                             WORK + r"\session_daemon.py"],
                            cwd=WORK, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    threading.Thread(target=reader, args=(proc,), daemon=True).start()
    time.sleep(2)
    w("登录 %d" % UID)
    proc.stdin.write(json.dumps({"cmd": "login", "uid": UID, "mode": 1, "field": 1}) + "\n")
    proc.stdin.flush()
    t0 = time.time()
    while time.time() - t0 < 70:
        if st["online"] or st["error"]:
            break
        time.sleep(0.5)
    if not st["online"]:
        w("登录失败: %s" % " | ".join(st["msgs"][-3:]))
        return 1
    w("登录成功，开始（rounds=1）")
    proc.stdin.write(json.dumps({"cmd": "start", "rounds": 1,
                                 "daily_max": 150, "max_battle_sec": 180}) + "\n")
    proc.stdin.flush()
    t1 = time.time()
    while time.time() - t1 < MAX_SECONDS:
        if st["done"] or st["error"]:
            break
        time.sleep(1)
    w("停止")
    try:
        proc.stdin.write('{"cmd":"stop"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(5)
    try:
        proc.stdin.write('{"cmd":"quit"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(2)
    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    w("=== 事件汇总 ===")
    for e in st["events"][-12:]:
        w("  " + str(e)[:180])
    return 0


if __name__ == "__main__":
    sys.exit(main())
