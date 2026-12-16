# -*- coding: utf-8 -*-
"""20:50 后自动跑 10 局 3v3 验证（新号 119049465）。"""
import os
import subprocess
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
TARGET = time.mktime(time.strptime("2026-12-01 20:50:30", "%Y-%m-%d %H:%M:%S"))
LOG = os.path.join(WORK, "sched_batch_out.txt")


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main():
    wait = TARGET - time.time()
    log("定时任务启动：等待 %.0f 秒（目标 20:50:30）" % wait)
    time.sleep(max(0, wait))
    env = dict(os.environ)
    env.update({
        "FLASH_DRY": "", "FLASH_CHECK_UNBAN": "", "FLASH_MATCH_PROBE": "",
        "FLASH_TRIES": "2", "FLASH_ROUNDS": "10", "FLASH_SERVER": "",
        "PEAK_MAX_PER_HOUR": "30", "PEAK_MIN_GAP": "12",
        "MATCH_TOTAL_SEC": "180", "RESTART_TRIES": "2",
        "SURRENDER_AFTER_ROUNDS": "0", "FLASH_DEBUG_BATTLE": "1",
        "DAILY_MAX_MATCHES": "40",
    })
    outfile = os.path.join(WORK, "test_119049465_batch10_v3.txt")
    log("开始跑 10 局 → %s" % outfile)
    with open(outfile, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "flash_bot.py"),
                             "119049465", "1", "1", "420"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env,
                            cwd=WORK).returncode
    log("批次结束 exit=%d" % rc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
