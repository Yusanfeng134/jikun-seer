# -*- coding: utf-8 -*-
"""自动重试：等账号顶号状态释放后登录并连打 3 局，全程写 live2_test.log。"""
import json
import subprocess
import sys
import threading
import time

EXE = r"E:\seer研究室\work\dist\SeerPeakClient\SeerPeakClient.exe"
LOG = r"E:\seer研究室\work\live2_test.log"
UID = 119049465
TRIES = 10
RETRY_GAP = 150
TARGET_ROUNDS = 3
MAX_BATTLE_SECONDS = 420

fh = open(LOG, "w", encoding="utf-8")


def w(line):
    fh.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), line))
    fh.flush()


def run_once():
    st = {"online": False, "error": False, "done": 0, "last": ""}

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
                if ev.get("state") == "online":
                    st["online"] = True
                if ev.get("state") == "error":
                    st["error"] = True
                    st["last"] = ev.get("msg") or ""
            elif t == "log":
                msg = ev.get("line") or ""
                w("LOG " + msg[:230])
                if "局结果" in msg:
                    st["done"] += 1

    proc = subprocess.Popen([EXE, "--mode", "daemon"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    threading.Thread(target=reader, args=(proc,), daemon=True).start()
    time.sleep(2)
    proc.stdin.write(json.dumps({"cmd": "login", "uid": UID, "mode": 1, "field": 1}) + "\n")
    proc.stdin.flush()
    t0 = time.time()
    while time.time() - t0 < 75:
        if st["online"] or st["error"]:
            break
        time.sleep(0.5)
    if not st["online"]:
        w("登录失败（%s），稍后重试" % (st["last"] or "超时"))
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
        return False
    w("登录成功，开始连打")
    proc.stdin.write(json.dumps({"cmd": "start", "rounds": 0, "daily_max": 150,
                                 "max_battle_sec": 240}) + "\n")
    proc.stdin.flush()
    t1 = time.time()
    while time.time() - t1 < MAX_BATTLE_SECONDS:
        if st["done"] >= TARGET_ROUNDS or st["error"]:
            break
        time.sleep(1)
    w("发送停止")
    try:
        proc.stdin.write('{"cmd":"stop"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(20)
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
    w("本轮结束 rounds=%d" % st["done"])
    return True


def main():
    for i in range(1, TRIES + 1):
        w("=== 第 %d/%d 次尝试 ===" % (i, TRIES))
        try:
            if run_once():
                w("=== 完成，退出重试 ===")
                return 0
        except Exception as e:  # noqa: BLE001
            w("异常 %r" % (str(e)[:120],))
        if i < TRIES:
            w("等待 %d 秒后重试" % RETRY_GAP)
            time.sleep(RETRY_GAP)
    w("=== 所有尝试均失败 ===")
    return 1


if __name__ == "__main__":
    sys.exit(main())
