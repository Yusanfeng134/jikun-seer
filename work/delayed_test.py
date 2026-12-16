# -*- coding: utf-8 -*-
"""冷却 15 分钟后做一次单次 flash_bot 尝试（避免风控升级）。"""
import os
import subprocess
import sys
import time

time.sleep(900)
env = dict(os.environ)
env["FLASH_TRIES"] = "1"
env["FLASH_SERVER"] = "101.35.207.167:1278"
log_path = r"E:\seer研究室\work\flashbot13_out.txt"
with open(log_path, "w", encoding="utf-8") as fh:
    subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                    r"E:\seer研究室\work\flash_bot.py", "926097051", "2", "11", "300"],
                   stdout=fh, stderr=subprocess.STDOUT, env=env)
print("done")
