# -*- coding: utf-8 -*-
"""自动重试：反复跑 battle_bot，直到出现 2503/2504（开战）或达到轮次上限。

用法: python auto_retry.py [rounds] [secs_per_round] [uid] [mode]
日志: work/runtime_logs/battle_*_autoN.log + work/auto_retry_out.txt
"""
import os
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOGS = os.path.join(WORK, "runtime_logs")
OUT = os.path.join(WORK, "auto_retry_out.txt")

rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 30
secs = int(sys.argv[2]) if len(sys.argv) > 2 else 260
uid = sys.argv[3] if len(sys.argv) > 3 else "916411792"
mode = sys.argv[4] if len(sys.argv) > 4 else "1"
server = sys.argv[5] if len(sys.argv) > 5 else "124.220.171.66:1248"


def log(m):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), m)
    print(line, flush=True)
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def newest_log(tag):
    best = None
    try:
        for f in os.listdir(LOGS):
            if tag in f and f.endswith(".log"):
                p = os.path.join(LOGS, f)
                if best is None or os.path.getmtime(p) > os.path.getmtime(best):
                    best = p
    except OSError:
        pass
    return best


def analyze(path):
    txt = ""
    if path:
        try:
            txt = open(path, encoding="utf-8", errors="ignore").read()
        except OSError:
            pass
    return {
        "matched": "匹配成功" in txt,
        "bp_ack": txt.count("<- S2C 45144"),
        "s2503": "<- S2C 2503" in txt,
        "s2504": "<- S2C 2504" in txt,
        "battle": "⚔ battle start" in txt,
        "turns": len(re.findall(r"turn \d+ \(", txt)),
        "s2506": "<- S2C 2506" in txt,
        "closed": "socket closed" in txt,
    }


def main():
    log("=== auto_retry 开始：rounds=%d secs=%d uid=%s mode=%s ==="
        % (rounds, secs, uid, mode))
    for i in range(rounds):
        tag = "auto%02d_%s" % (i + 1, time.strftime("%H%M%S"))
        cmd = [PY, "-X", "utf8", os.path.join(WORK, "battle_bot.py"),
               "--execute", "--uid", uid, "--mode", mode,
               "--server", server,
               "--seconds", str(secs), "--tag", tag]
        t0 = time.time()
        try:
            subprocess.run(cmd, cwd=WORK, timeout=secs + 300,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            pass
        dur = time.time() - t0
        r = analyze(newest_log(tag))
        log("round %d/%d %.0fs 匹配=%s BP_ACK=%d 2503=%s 2504=%s 开战=%s "
            "回合=%d 2506=%s"
            % (i + 1, rounds, dur, r["matched"], r["bp_ack"],
               r["s2503"], r["s2504"], r["battle"], r["turns"], r["s2506"]))
        if r["s2504"] or r["battle"] or r["turns"] > 0:
            log("🎉 检测到开战/回合！停止重试。日志=%s" % newest_log(tag))
            return 0
        time.sleep(6)
    log("=== auto_retry 结束（达到轮次上限，无开战）===")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
