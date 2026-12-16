# -*- coding: utf-8 -*-
"""918 解禁验证（推算 11-27 22:26 解禁）：22:27 自动跑 3v3。

3v3 无时间限制；顺便验证迁移后的服务器链路、匹配、BP、加载、换宠修复。
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-27 22:27:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 22:27）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
for k in ("FLASH_SERVER", "FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
    env.pop(k, None)
env.update({
    "FLASH_TRIES": "2",
    "FLASH_ROUNDS": "1",
    "PEAK_MAX_PER_HOUR": "6",
    "PEAK_MIN_GAP": "30",
    "MATCH_TOTAL_SEC": "150",
    "RESTART_TRIES": "2",
    "HUMAN_PACE_MIN": "5",
    "HUMAN_PACE_MAX": "20",
    "SURRENDER_AFTER_ROUNDS": "30",
})
out = r"E:\seer研究室\work\test_918_2227_3v3.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "918384667", "1", "1", "300"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
