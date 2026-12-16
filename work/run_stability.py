# -*- coding: utf-8 -*-
"""小号 3v3 稳定性测试：连续跑 N 轮 battle_bot，统计登录/进巅峰/匹配/BP/开战情况。

用法：
  python run_stability.py <rounds> [seconds_per_round] [uid] [mode]
"""
import os
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOGS = os.path.join(WORK, "runtime_logs")

uid = sys.argv[3] if len(sys.argv) > 3 else "916411792"
mode = sys.argv[4] if len(sys.argv) > 4 else "1"
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3
secs = int(sys.argv[2]) if len(sys.argv) > 2 else 240

SUMMARY = []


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
    def has(pat):
        return bool(re.search(pat, txt))
    res = {
        "login": has(r"✅ login"),
        "peak": has(r"进巅峰成功"),
        "matched": has(r"匹配成功"),
        "bp_ack": txt.count("<- S2C 45144"),
        "s2503": has(r"<- S2C 2503"),
        "s2504": has(r"<- S2C 2504"),
        "s2506": has(r"<- S2C 2506"),
        "battle": has(r"⚔ battle start"),
        "turns": len(re.findall(r"turn \d+ \(", txt)),
        "closed": "socket closed" in txt,
        "timeout": "超时" in txt,
    }
    return res


def main():
    t_all = time.time()
    for i in range(rounds):
        tag = "stab%d_%s" % (i + 1, time.strftime("%H%M%S"))
        cmd = [PY, "-X", "utf8", os.path.join(WORK, "battle_bot.py"),
               "--execute", "--uid", uid, "--mode", mode,
               "--server", "111.229.85.11:1266",
               "--seconds", str(secs), "--tag", tag]
        print("[%s] === round %d/%d tag=%s ==="
              % (time.strftime("%H:%M:%S"), i + 1, rounds, tag), flush=True)
        t0 = time.time()
        try:
            p = subprocess.run(cmd, cwd=WORK, timeout=secs + 300,
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
        dur = time.time() - t0
        r = analyze(newest_log(tag))
        r.update({"round": i + 1, "tag": tag, "rc": rc, "dur": round(dur, 1)})
        SUMMARY.append(r)
        print("[%s] round %d 完成 %.0fs rc=%s: 登录=%s 进巅峰=%s 匹配=%s "
              "BP_ACK=%d 2503=%s 2504=%s 开战=%s 回合=%d 2506=%s closed=%s"
              % (time.strftime("%H:%M:%S"), i + 1, dur, rc,
                 r["login"], r["peak"], r["matched"], r["bp_ack"],
                 r["s2503"], r["s2504"], r["battle"], r["turns"],
                 r["s2506"], r["closed"]), flush=True)
        if i + 1 < rounds:
            time.sleep(4)
    print("=" * 70)
    print("合计 %.1f 分钟" % ((time.time() - t_all) / 60))
    ok = sum(1 for r in SUMMARY if r["login"])
    mt = sum(1 for r in SUMMARY if r["matched"])
    bt = sum(1 for r in SUMMARY if r["battle"])
    print("登录成功 %d/%d，匹配成功 %d/%d，开战 %d/%d"
          % (ok, len(SUMMARY), mt, len(SUMMARY), bt, len(SUMMARY)))
    for r in SUMMARY:
        print("  round %d rc=%s %.0fs 匹配=%s BP_ACK=%d 2504=%s 回合=%d"
              % (r["round"], r["rc"], r["dur"], r["matched"],
                 r["bp_ack"], r["s2504"], r["turns"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
