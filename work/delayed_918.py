# -*- coding: utf-8 -*-
"""冷却 15 分钟后跑一次 918384667 的 3v3（防禁赛参数）。"""
import os
import subprocess
import time

time.sleep(600)
env = dict(os.environ)
env.update({
    "FLASH_TRIES": "1",
    "FLASH_ROUNDS": "2",
    "FLASH_SERVER": "101.35.207.167:1278",
    "PEAK_MAX_PER_HOUR": "6",
    "PEAK_MIN_GAP": "60",
})
log_path = r"E:\seer研究室\work\flashbot_918_3v3e.txt"
with open(log_path, "w", encoding="utf-8") as fh:
    subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                    r"E:\seer研究室\work\flash_bot.py", "918384667", "1", "1", "300"],
                   stdout=fh, stderr=subprocess.STDOUT, env=env)
print("done")
