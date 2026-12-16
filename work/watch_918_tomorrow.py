# -*- coding: utf-8 -*-
"""918384667 明天（11-26）11:00 起自动看护：每 40 分钟探测一次 3v3 资格，
一旦可进巅峰立即跑 2 局 3v3 并把结果写日志。

注意：排位赛 11:00-23:00 才开放，其余时段的探测无意义。
"""
import os
import subprocess
import time

UID = 918384667
LOG = r"E:\seer研究室\work\watch_918_log2.txt"
START = time.mktime(time.strptime("2026-11-27 10:50:00", "%Y-%m-%d %H:%M:%S"))
END = time.mktime(time.strptime("2026-11-27 23:00:00", "%Y-%m-%d %H:%M:%S"))
INTERVAL = 40 * 60


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def check():
    env = dict(os.environ)
    env["FLASH_CHECK_UNBAN"] = "1"
    env["FLASH_UID"] = str(UID)
    env["FLASH_SERVER"] = "101.35.207.167:1278"
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=env, timeout=180).returncode
    return rc == 0


def run_full():
    env = dict(os.environ)
    env.pop("FLASH_CHECK_UNBAN", None)
    env.update({
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "2",
        "FLASH_SERVER": "101.35.207.167:1278",
        "PEAK_MAX_PER_HOUR": "3",
        "PEAK_MIN_GAP": "150",
    })
    out = r"E:\seer研究室\work\watch_918_battle2.txt"
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                             r"E:\seer研究室\work\flash_bot.py", str(UID), "1", "1", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    log("完整流程 exit=%d（%s）" % (rc, out))
    return rc


def main():
    wait = max(0, START - time.time())
    log("=== 918 明日看护已排队，%.0f 秒后开始（%s） ==="
        % (wait, time.strftime("%m-%d %H:%M", time.localtime(START))))
    time.sleep(wait)
    log("=== 918 看护开始（11:00 后每 %d 分钟探测） ===" % (INTERVAL // 60))
    i = 0
    while time.time() < END:
        i += 1
        try:
            ok = check()
        except Exception as e:
            ok = False
            log("探测异常: %r" % (str(e)[:80],))
        log("第 %d 次探测: %s" % (i, "可进巅峰 ✅" if ok else "仍被拒 ❌"))
        if ok:
            log("检测到解禁 → 跑 2 局 3v3")
            rc = run_full()
            if rc == 0:
                log("2 局跑完，看护结束")
                return 0
            log("流程失败 exit=%d，30 分钟后再试" % rc)
            time.sleep(1800)
            continue
        time.sleep(INTERVAL)
    log("看护结束（今日未解禁）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
