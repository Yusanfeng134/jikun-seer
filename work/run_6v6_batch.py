# -*- coding: utf-8 -*-
"""916 6v6 连续多局（每局独立进程，避免同会话问题）：默认 3 局。"""
import os
import subprocess
import sys
import time

PY = r"C:\py312\python.exe"
BOT = r"E:\seer研究室\work\flash_bot.py"
UID = int(os.environ.get("BATCH_UID", "916411792"))
MODE = int(os.environ.get("BATCH_MODE", "2"))
FIELD = int(os.environ.get("BATCH_FIELD", "11"))
ROUNDS = int(os.environ.get("BATCH_COUNT", "3"))


def main():
    ok = 0
    for i in range(1, ROUNDS + 1):
        env = dict(os.environ)
        env.pop("FLASH_DRY", None)
        env.pop("FLASH_CHECK_UNBAN", None)
        env.pop("FLASH_MATCH_PROBE", None)
        env.update({
            "FLASH_TRIES": "1",
            "FLASH_ROUNDS": "1",
            "FLASH_SERVER": "",
            "PEAK_MAX_PER_HOUR": os.environ.get("BATCH_PEAK_MAX", "15"),
            "PEAK_MIN_GAP": "20",
            "MATCH_TOTAL_SEC": "150",
            "RESTART_TRIES": "1",
            "SURRENDER_AFTER_ROUNDS": "0",
            "FLASH_DEBUG_BATTLE": os.environ.get("BATCH_DEBUG", "0"),
            "DAILY_MAX_MATCHES": os.environ.get("BATCH_DAILY_MAX", "30"),
        })
        out = r"E:\seer研究室\work\test_916_6v6_batch_%d.txt" % i
        print("[%s] 第 %d/%d 局开始" % (time.strftime("%H:%M:%S"), i, ROUNDS), flush=True)
        with open(out, "w", encoding="utf-8") as fh:
            rc = subprocess.run([PY, "-X", "utf8", BOT, str(UID), str(MODE), str(FIELD), "420"],
                                stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
        print("[%s] 第 %d 局结束 exit=%d（%s）" % (time.strftime("%H:%M:%S"), i, rc, out), flush=True)
        if rc == 0:
            ok += 1
        elif rc not in (4,):
            print("  非正常退出，停止批次", flush=True)
            break
        if i < ROUNDS:
            wait = 20
            print("  等待 %d 秒再开下一局" % wait, flush=True)
            time.sleep(wait)
    print("批次完成：成功 %d/%d" % (ok, ROUNDS), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
