# -*- coding: utf-8 -*-
"""6v6 v2 验证（限流自动等待）：累计完成 10 局或 8 次子进程后退出。"""
import os
import re
import subprocess
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "run_6v6_v2_log.txt")
UID = "119049465"
TARGET = 10
MAX_RUNS = 8


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def read_text(path):
    raw = open(path, "rb").read()
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def main():
    env = dict(os.environ)
    env.update({
        "FLASH_DRY": "", "FLASH_CHECK_UNBAN": "", "FLASH_MATCH_PROBE": "",
        "FLASH_TRIES": "1", "FLASH_ROUNDS": "5", "FLASH_SERVER": "",
        "PEAK_MAX_PER_HOUR": "30", "PEAK_MIN_GAP": "12",
        "MATCH_TOTAL_SEC": "180", "RESTART_TRIES": "1",
        "SURRENDER_AFTER_ROUNDS": "0", "FLASH_DEBUG_BATTLE": "1",
        "DAILY_MAX_MATCHES": "120", "PEAK_ENTER_FIELD": "11",
        "BATTLE_START_TIMEOUT": "60",
        "FLASH_BP_V2": "1", "FLASH_MATCHUP_SWITCH": "1",
    })
    total = 0
    runs = 0
    idx = 0
    while runs < MAX_RUNS and total < TARGET:
        idx += 1
        outfile = os.path.join(WORK, "test_119049465_6v6_v2_%d.txt" % idx)
        log("=== 运行 %d（已累计 %d 局，目标 %d）===" % (idx, total, TARGET))
        with open(outfile, "w", encoding="utf-8") as fh:
            rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "flash_bot.py"),
                                 UID, "2", "11", "420"],
                                stdout=fh, stderr=subprocess.STDOUT, env=env,
                                cwd=WORK, timeout=1200).returncode
        text = read_text(outfile)
        settles = text.count("战斗结束")
        total += settles
        log("  exit=%d 战斗=%d 累计=%d" % (rc, settles, total))
        if rc == 5:
            log("  频率限制，等待 200 秒后重试")
            time.sleep(200)
            continue
        runs += 1
        if total >= TARGET:
            break
        time.sleep(20)
    log("结束：累计完整战斗 %d 局" % total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
