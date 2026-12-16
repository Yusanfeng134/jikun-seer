# -*- coding: utf-8 -*-
"""12:01 验证 3v3 匹配（疑似白天非开放时段；开放后应秒配）。"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-29 12:01:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 12:01）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
for k in ("FLASH_SERVER", "FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
    env.pop(k, None)
env.update({
    "FLASH_TRIES": "1",
    "FLASH_ROUNDS": "1",
    "PEAK_MAX_PER_HOUR": "30",
    "PEAK_MIN_GAP": "15",
    "MATCH_TOTAL_SEC": "300",   # 等 5 分钟，不早断（避免匹配冷却）
    "RESTART_TRIES": "1",
    "SURRENDER_AFTER_ROUNDS": "0",
    "FLASH_DEBUG_BATTLE": "1",
    "FLASH_DEBUG_MATCH": "1",
    "DAILY_MAX_MATCHES": "40",
})
out = r"E:\seer研究室\work\test_916_noon_match.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "916411792", "1", "1", "420"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
