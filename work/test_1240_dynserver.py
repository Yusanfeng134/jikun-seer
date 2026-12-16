# -*- coding: utf-8 -*-
"""12:40 自动重测：服务器迁移/维护后的第一次连接（动态服务器列表）。

不设置 FLASH_SERVER，让客户端使用网关返回的最新游戏服列表。
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-27 13:35:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 12:40）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
for k in ("FLASH_SERVER",):
    env.pop(k, None)
env.update({
    "FLASH_TRIES": "2",
    "FLASH_ROUNDS": "1",
    "PEAK_MAX_PER_HOUR": "6",
    "PEAK_MIN_GAP": "30",
    "MATCH_TOTAL_SEC": "150",
    "HUMAN_PACE_MIN": "5",
    "HUMAN_PACE_MAX": "20",
    "RESTART_TRIES": "2",
    "SURRENDER_AFTER_ROUNDS": "30",
})
out = r"E:\seer研究室\work\test_1335_dynserver.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "919067599", "1", "1", "300"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
