# -*- coding: utf-8 -*-
"""等待频率限制窗口后，自动补跑 3v3 稳定性批次（默认 5 局）。"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-29 02:53:00", "%Y-%m-%d %H:%M:%S"))
wait = max(0, TARGET - time.time())
print("等待 %.0f 秒（目标 02:53，避开每小时 15 次限制）" % wait, flush=True)
time.sleep(wait)

env = dict(os.environ)
env.update({
    "BATCH_UID": "916411792",
    "BATCH_MODE": "1",
    "BATCH_FIELD": "1",
    "BATCH_COUNT": "5",
    "BATCH_DEBUG": "1",
    "BATCH_PEAK_MAX": "30",
})
out = r"E:\seer研究室\work\run_3v3_resume_console.txt"
with open(out, "w", encoding="utf-8") as fh:
    rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                         r"E:\seer研究室\work\run_6v6_batch.py"],
                        stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
print("批次脚本 exit=%d" % rc, flush=True)
