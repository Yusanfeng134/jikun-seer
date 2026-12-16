# -*- coding: utf-8 -*-
"""巅峰可用性监控 v3（健壮版）：每 15 分钟探测；入场可用→先跑 1 局，成功→补 9 局。

特点：
- 主循环整体 try/except，任何异常记录后继续；
- 每轮写心跳日志，便于确认进程存活；
- 日志：watch_v3_log.txt
"""
import os
import subprocess
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "watch_v3_log.txt")
UIDS = [918384667, 916411792]
INTERVAL = 15 * 60


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def probe_entry(uid):
    r = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "quick_peak_probe.py"),
                        str(uid), "4", "1"], capture_output=True, text=True,
                       timeout=240, cwd=WORK, encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    ok = ("\u2705" in out) or ("45137 \u63a5\u53d7" in out)
    log("probe %d: %s" % (uid, "入场可用" if ok else "入场不可用"))
    return ok


def base_env():
    env = dict(os.environ)
    env.update({
        "FLASH_DRY": "", "FLASH_CHECK_UNBAN": "", "FLASH_MATCH_PROBE": "",
        "FLASH_TRIES": "1", "FLASH_ROUNDS": "1", "FLASH_SERVER": "",
        "PEAK_MAX_PER_HOUR": "30", "PEAK_MIN_GAP": "10",
        "MATCH_TOTAL_SEC": "180", "RESTART_TRIES": "1",
        "SURRENDER_AFTER_ROUNDS": "0", "FLASH_DEBUG_BATTLE": "1",
        "DAILY_MAX_MATCHES": "40",
    })
    return env


def first_round(uid):
    outfile = os.path.join(WORK, "watch_v3_first_%d.txt" % uid)
    log("先跑 1 局验证（uid=%d）→ %s" % (uid, outfile))
    with open(outfile, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "flash_bot.py"),
                             str(uid), "1", "1", "180"],
                            stdout=fh, stderr=subprocess.STDOUT, env=base_env(),
                            cwd=WORK, timeout=600).returncode
    log("首局 exit=%d" % rc)
    return rc == 0


def run_rest(uid, count=9):
    env = dict(os.environ)
    env.update({
        "BATCH_UID": str(uid), "BATCH_MODE": "1", "BATCH_FIELD": "1",
        "BATCH_COUNT": str(count), "BATCH_DEBUG": "1",
        "BATCH_PEAK_MAX": "30", "BATCH_DAILY_MAX": "40",
    })
    outfile = os.path.join(WORK, "watch_v3_batch_%d.txt" % uid)
    log("补跑 %d 局（uid=%d）→ %s" % (count, uid, outfile))
    with open(outfile, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "run_6v6_batch.py")],
                            stdout=fh, stderr=subprocess.STDOUT, env=env,
                            cwd=WORK, timeout=3600).returncode
    log("补充批次结束 exit=%d" % rc)
    return rc


def main():
    log("watch v3 启动：每 %d 分钟探测；入场可用→1 局验证→补 9 局" % (INTERVAL // 60))
    while True:
        try:
            for uid in UIDS:
                try:
                    if probe_entry(uid) and first_round(uid):
                        run_rest(uid, 9)
                        log("验证完成（uid=%d），监控退出" % uid)
                        return 0
                except Exception as e:  # noqa: BLE001
                    log("uid=%d 处理异常: %r" % (uid, str(e)[:80]))
            log("本轮结束，%d 分钟后重试" % (INTERVAL // 60))
        except Exception as e:  # noqa: BLE001
            log("主循环异常: %r" % (str(e)[:100],))
        time.sleep(INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
