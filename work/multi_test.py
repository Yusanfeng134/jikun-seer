# -*- coding: utf-8 -*-
"""多号并行测试：每个账号一个独立 daemon（源码模式），独立频率文件/日志。

用法: python multi_test.py <局数> <uid1> <uid2> ...
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

WORK = r"E:\seer研究室\work"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
UIDS = [int(x) for x in sys.argv[2:]] or [919067599, 918384667]
DEADLINE = time.time() + 1500
LOG = os.path.join(WORK, "multi_test.log")

fh = open(LOG, "w", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


class Worker:
    def __init__(self, uid):
        self.uid = uid
        self.proc = None
        self.stats = {"online": False, "error": False, "games": [], "msgs": []}
        self.lines = []
        self.rate_file = os.path.join(WORK, "rate_%d.json" % uid)
        try:
            os.remove(self.rate_file)
        except OSError:
            pass

    def start(self):
        env = os.environ.copy()
        env["PEAK_RATE_FILE"] = self.rate_file
        env["PEAK_MAX_PER_HOUR"] = "25"
        env["PEAK_MIN_GAP"] = "60"
        self.proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-u",
             os.path.join(WORK, "session_daemon.py")],
            cwd=WORK, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", bufsize=1)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for raw in self.proc.stdout:
            line = raw.rstrip("\n")
            self.lines.append(line)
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
                    self.stats["online"] = True
                if s == "error":
                    self.stats["error"] = True
            elif t == "log":
                m = ev.get("line") or ""
                if any(k in m for k in ("局结果", "战斗结束", "匹配成功", "匹配失败",
                                        "BP未被采纳", "技能无效", "连接断开", "频率限制")):
                    self.stats["msgs"].append(m)
                    w("[%d] %s" % (self.uid, m[:200]))
                mm = re.search(r"result=\{[^}]*reason.:\s*(\d+)[^}]*roundNum.:\s*(\d+)[^}]*won.:\s*(True|False)", m)
                if mm:
                    self.stats["games"].append((int(mm.group(1)), int(mm.group(2)),
                                                mm.group(3) == "True"))

    def send(self, obj):
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except Exception:  # noqa: BLE001
            pass

    def stop(self):
        try:
            self.proc.stdin.write('{"cmd":"stop"}\n')
            self.proc.stdin.flush()
        except Exception:  # noqa: BLE001
            pass


def main():
    w("多号并行测试: %s, 每号 %d 局" % (UIDS, ROUNDS))
    workers = [Worker(u) for u in UIDS]
    for wk in workers:
        wk.start()
    time.sleep(2)
    for wk in workers:
        wk.send({"cmd": "login", "uid": wk.uid, "mode": 1, "field": 1})
    t0 = time.time()
    while time.time() - t0 < 60:
        if all(wk.stats["online"] or wk.stats["error"] for wk in workers):
            break
        time.sleep(1)
    for wk in workers:
        if wk.stats["online"]:
            w("[%d] 登录成功，开始 %d 局" % (wk.uid, ROUNDS))
            wk.send({"cmd": "start", "rounds": ROUNDS, "daily_max": 150,
                     "max_battle_sec": 240, "max_per_hour": 25, "min_gap": 60})
        else:
            w("[%d] 登录失败/异常" % wk.uid)
    while time.time() < DEADLINE:
        done = 0
        for wk in workers:
            if len(wk.stats["games"]) >= ROUNDS or wk.stats["error"]:
                done += 1
        if done == len(workers):
            break
        time.sleep(2)
    for wk in workers:
        wk.stop()
    time.sleep(6)
    w("===== 汇总 =====")
    for wk in workers:
        games = wk.stats["games"]
        wins = sum(1 for g in games if g[2])
        w("[%d] 完成 %d 局, 胜 %d 负 %d, 明细=%s"
          % (wk.uid, len(games), wins, len(games) - wins,
             [(g[0], g[1], "胜" if g[2] else "负") for g in games]))
        for wk2 in workers:
            try:
                wk2.send({"cmd": "quit"})
            except Exception:  # noqa: BLE001
                pass
    for wk in workers:
        try:
            wk.proc.terminate()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
