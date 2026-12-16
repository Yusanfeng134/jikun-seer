# -*- coding: utf-8 -*-
"""巅峰可用性监控 v2：每 20 分钟探测入场；入场可用后先跑 1 局验证，成功再补 9 局。

- 入场探测：quick_peak_probe <uid> 4 1（45137 入场 field 恒 1）
- 首局：flash_bot <uid> 1 1（ROUNDS=1），exit==0 表示完成战斗
- 首局成功后：run_6v6_batch.py 跑 9 局
- 3v3/6v6 同一入场；6v6 是否开放由匹配决定，这里只做 3v3
"""
import os
import subprocess
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "watch_v2_log.txt")
UIDS = [918384667, 916411792]
INTERVAL = 20 * 60


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def probe_entry(uid):
    try:
        r = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "quick_peak_probe.py"),
                            str(uid), "4", "1"], capture_output=True, text=True,
                           timeout=240, cwd=WORK, encoding="utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        log("probe %d 异常: %r" % (uid, str(e)[:60]))
        return False
    out = (r.stdout or "") + (r.stderr or "")
    ok = ("\u2705" in out) or ("45137 \u63a5\u53d7" in out)
    log("probe %d: %s" % (uid, "入场可用" if ok else "入场不可用"))
    return ok


def base_env(uid):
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


def try_first_round(uid):
    outfile = os.path.join(WORK, "watch_v2_first_%d.txt" % uid)
    log("先跑 1 局验证（uid=%d）→ %s" % (uid, outfile))
    try:
        rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "flash_bot.py"),
                             str(uid), "1", "1", "180"],
                            stdout=open(outfile, "w", encoding="utf-8"),
                            stderr=subprocess.STDOUT, env=base_env(uid), cwd=WORK,
                            timeout=600).returncode
    except Exception as e:  # noqa: BLE001
        log("首局异常: %r" % (str(e)[:80]))
        return False
    log("首局 exit=%d" % rc)
    return rc == 0


def run_rest(uid, count=9):
    env = dict(os.environ)
    env.update({
        "BATCH_UID": str(uid), "BATCH_MODE": "1", "BATCH_FIELD": "1",
        "BATCH_COUNT": str(count), "BATCH_DEBUG": "1",
        "BATCH_PEAK_MAX": "30", "BATCH_DAILY_MAX": "40",
    })
    outfile = os.path.join(WORK, "watch_v2_batch_%d.txt" % uid)
    log("补跑 %d 局（uid=%d）→ %s" % (count, uid, outfile))
    rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "run_6v6_batch.py")],
                        stdout=open(outfile, "w", encoding="utf-8"),
                        stderr=subprocess.STDOUT, env=env, cwd=WORK).returncode
    log("补充批次结束 exit=%d" % rc)
    return rc


def main():
    log("watch v2 启动：每 %d 分钟探测入场，成功即 1+9 局验证" % (INTERVAL // 60))
    while True:
        for uid in UIDS:
            if not probe_entry(uid):
                continue
            if try_first_round(uid):
                run_rest(uid, 9)
                log("验证完成，退出监控")
                return 0
            log("uid=%d 入场可用但匹配失败（队列空），继续等待" % uid)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
