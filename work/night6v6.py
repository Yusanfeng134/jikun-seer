# -*- coding: utf-8 -*-
"""20:05 自动跑 6v6 验证（918，野区 20:00 开放）：先探测 45137(field=11)，通过则跑 10 局。"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-30 20:05:00", "%Y-%m-%d %H:%M:%S"))
WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "night6v6_log.txt")


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main():
    wait = TARGET - time.time()
    log("6v6 夜间验证启动，等待 %.0f 秒（目标 20:05）" % wait)
    time.sleep(max(0, wait))
    for uid in (918384667, 916411792):
        r = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "quick_peak_probe.py"),
                            str(uid), "6", "11"], capture_output=True, text=True,
                           timeout=300, cwd=WORK, encoding="utf-8", errors="replace")
        out = (r.stdout or "") + (r.stderr or "")
        if "\u2705" in out or "45137 \u63a5\u53d7" in out:
            log("uid=%d 6v6 可进巅峰，开始跑 10 局" % uid)
            env = dict(os.environ)
            env.update({
                "BATCH_UID": str(uid), "BATCH_MODE": "2", "BATCH_FIELD": "11",
                "BATCH_COUNT": "10", "BATCH_DEBUG": "1",
                "BATCH_PEAK_MAX": "30", "BATCH_DAILY_MAX": "40",
            })
            outfile = os.path.join(WORK, "night6v6_batch_%d.txt" % uid)
            with open(outfile, "w", encoding="utf-8") as fh:
                rc = subprocess.run([PY, "-X", "utf8",
                                     os.path.join(WORK, "run_6v6_batch.py")],
                                    stdout=fh, stderr=subprocess.STDOUT, env=env,
                                    cwd=WORK).returncode
            log("6v6 批次结束 uid=%d exit=%d → %s" % (uid, rc, outfile))
            return 0
        log("uid=%d 6v6 不可进巅峰" % uid)
    log("两个账号 6v6 均不可用")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
