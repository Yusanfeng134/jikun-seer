# -*- coding: utf-8 -*-
"""00:05 自动验证新策略（3v3，1 局）：每日上限已重置。

验证点：
  - BP 日志出现“对手属性/对手宠物(种XXXX)”
  - 战斗日志出现 [策略] 对手场上 species/属性、技能克制倍率
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-29 00:05:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 00:05）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
for k in ("FLASH_SERVER", "FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
    env.pop(k, None)
env.update({
    "FLASH_TRIES": "1",
    "FLASH_ROUNDS": "1",
    "PEAK_MAX_PER_HOUR": "10",
    "PEAK_MIN_GAP": "20",
    "MATCH_TOTAL_SEC": "150",
    "RESTART_TRIES": "1",
    "SURRENDER_AFTER_ROUNDS": "0",
    "FLASH_DEBUG_BATTLE": "1",
    "DAILY_MAX_MATCHES": "30",
})
out = r"E:\seer研究室\work\test_916_strategy_0005.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "916411792", "1", "1", "420"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
