# -*- coding: utf-8 -*-
"""23:45 918 换宠验证（预计 22:41 异常战斗造成的限制约 1 小时后解除）。

带战斗调试日志：输出 FSM must_switch/my_active 状态，验证 2407 换宠是否能被服务器确认。
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-27 23:45:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 23:45）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
for k in ("FLASH_SERVER", "FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
    env.pop(k, None)
env.update({
    "FLASH_TRIES": "1",
    "FLASH_ROUNDS": "1",
    "PEAK_MAX_PER_HOUR": "10",
    "PEAK_MIN_GAP": "30",
    "MATCH_TOTAL_SEC": "150",
    "RESTART_TRIES": "1",
    "SURRENDER_AFTER_ROUNDS": "25",
    "FLASH_DEBUG_BATTLE": "1",
})
out = r"E:\seer研究室\work\test_918_2345_switch.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "918384667", "1", "1", "300"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
