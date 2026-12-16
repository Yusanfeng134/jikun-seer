# -*- coding: utf-8 -*-
"""11:05 主号 3v3 验证（排位 11:00 开放）：
- 验证匹配冷却是否恢复（新逻辑：等 180 秒、卡匹配重发、不取消）
- 验证换宠修复（死宠后 2407 → 等 S2C 2407/2394 确认）
- 验证人类节奏 + 异常重启
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-27 11:05:00", "%Y-%m-%d %H:%M:%S"))
now = time.time()
wait = max(0, TARGET - now)
print("等待 %.0f 秒后开始（目标 %s）" % (wait, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(TARGET))),
      flush=True)
time.sleep(wait)

env = dict(os.environ)
env.update({
    "FLASH_TRIES": "1",
    "FLASH_ROUNDS": "1",
    "FLASH_SERVER": "101.35.207.167:1278",
    "PEAK_MAX_PER_HOUR": "5",
    "PEAK_MIN_GAP": "90",
    "HUMAN_PACE_MIN": "5",
    "HUMAN_PACE_MAX": "20",
    "RESTART_TRIES": "2",
    "SURRENDER_AFTER_ROUNDS": "30",
    "MATCH_TOTAL_SEC": "180",
})
out = r"E:\seer研究室\work\test_3v3_1105.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\flash_bot.py",
                         "919067599", "1", "1", "300"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("exit=%d" % rc, flush=True)
