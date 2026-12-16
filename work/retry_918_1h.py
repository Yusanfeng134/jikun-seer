# -*- coding: utf-8 -*-
"""1 小时后自动重试 918384667 的 3v3（带一次失败重试）。

计划：
  00:25 第一次：flash_bot 918384667 3v3(field=1) 2 连打
  若失败（慢会话/被拒），等 10 分钟再试一次
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-23 23:50:00", "%Y-%m-%d %H:%M:%S"))
now = time.time()
wait = max(0, TARGET - now)
print("等待 %.0f 秒后开始（目标 %s）" % (wait, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(TARGET))),
      flush=True)
time.sleep(wait)


def run(tag):
    env = dict(os.environ)
    env.update({
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "2",
        "FLASH_SERVER": "101.35.207.167:1278",
        "PEAK_MAX_PER_HOUR": "3",
        "PEAK_MIN_GAP": "150",
    })
    log_path = r"E:\seer研究室\work\flashbot_918_retry_%s.txt" % tag
    with open(log_path, "w", encoding="utf-8") as fh:
        rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                             r"E:\seer研究室\work\flash_bot.py", "918384667", "1", "1", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    print("attempt %s -> exit %d" % (tag, rc), flush=True)
    return rc


rc = run("1")
if rc != 0:
    print("第一次失败，等 10 分钟重试", flush=True)
    time.sleep(600)
    run("2")
print("DONE")
