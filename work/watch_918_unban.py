# -*- coding: utf-8 -*-
"""918384667 自动解禁看护：每 45 分钟轻量探测一次，一旦可进巅峰立即跑完整 3v3 流程。

- 探测 = 登录 + 一次 45137（被拒时不进战斗、不产生超时）
- 探测通过 = 45137 回执 4 字节 → 立即跑 flash_bot 2 局连打
- 最多看护 16 小时
"""
import os
import subprocess
import time

UID = 918384667
OUT = r"E:\seer研究室\work\watch_918_log.txt"
CHECK_INTERVAL = 45 * 60
MAX_ROUNDS = 22


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(OUT, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def check():
    env = dict(os.environ)
    env["FLASH_CHECK_UNBAN"] = "1"
    env["FLASH_UID"] = str(UID)
    env["FLASH_SERVER"] = "101.35.207.167:1278"
    t0 = time.time()
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=env, timeout=180).returncode
    return rc == 0, time.time() - t0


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
    log_path = r"E:\seer研究室\work\watch_918_battle.txt"
    with open(log_path, "w", encoding="utf-8") as fh:
        rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                             r"E:\seer研究室\work\flash_bot.py", str(UID), "1", "1", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    log("完整流程结束 exit=%d，日志 %s" % (rc, log_path))
    return rc


def main():
    log("=== 918 解禁看护启动，间隔 %d 分钟 ===" % (CHECK_INTERVAL // 60))
    for i in range(MAX_ROUNDS):
        ok, cost = check()
        log("第 %d 次探测: %s (%.1fs)" % (i + 1, "可进巅峰 ✅" if ok else "仍被拒 ❌", cost))
        if ok:
            log("检测到解禁，开始跑 2 局 3v3 ...")
            rc = run_full()
            if rc == 0:
                log("跑完 2 局，退出看护")
                return 0
            log("流程失败（exit=%d），30 分钟后再探测" % rc)
            time.sleep(1800)
            continue
        time.sleep(CHECK_INTERVAL)
    log("看护结束（未解禁）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
