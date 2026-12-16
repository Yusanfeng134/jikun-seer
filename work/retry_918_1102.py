# -*- coding: utf-8 -*-
"""今天 11:02 自动尝试 918384667 的 3v3（排位 11:00 开放）。

11:02 第一次：flash_bot 918384667 mode=1 field=1，2 局连打
失败则 11:16、11:30 再各试一次（每次间隔给服务器留冷却）
"""
import os
import subprocess
import time

TARGET = time.mktime(time.strptime("2026-11-24 11:02:00", "%Y-%m-%d %H:%M:%S"))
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
    log_path = r"E:\seer研究室\work\flashbot_918_1102_%s.txt" % tag
    with open(log_path, "w", encoding="utf-8") as fh:
        rc = subprocess.run([r"C:\py312\python.exe", "-X", "utf8",
                             r"E:\seer研究室\work\flash_bot.py", "918384667", "1", "1", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    print("attempt %s -> exit %d at %s" % (tag, rc, time.strftime("%H:%M:%S")), flush=True)
    return rc


for i, tag in enumerate(("1", "2", "3")):
    if i:
        print("等 14 分钟再试", flush=True)
        time.sleep(840)
    rc = run(tag)
    if rc == 0:
        print("成功完成，停止重试", flush=True)
        break
print("DONE")
