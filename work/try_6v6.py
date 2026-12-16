# -*- coding: utf-8 -*-
"""6v6 连续尝试：入场 field=11 + 匹配 mode=2，最多 N 次；每次战斗启动等待 45s。
目的：遇到正常完成 BP 的对手，验证 42283 → 2501/2503 → 开战 完整流程。
"""
import glob
import os
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "try_6v6_out.txt")
UID = "119049465"
MAX_TRIES = int(os.environ.get("TRY6V6_N", "5"))


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def read_text(path):
    raw = open(path, "rb").read()
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def main():
    env = dict(os.environ)
    env.update({
        "FLASH_DRY": "", "FLASH_CHECK_UNBAN": "", "FLASH_MATCH_PROBE": "",
        "FLASH_TRIES": "1", "FLASH_ROUNDS": "1", "FLASH_SERVER": "",
        "PEAK_MAX_PER_HOUR": "30", "PEAK_MIN_GAP": "5",
        "MATCH_TOTAL_SEC": "120", "RESTART_TRIES": "1",
        "SURRENDER_AFTER_ROUNDS": "0", "FLASH_DEBUG_BATTLE": "1",
        "DAILY_MAX_MATCHES": "90", "PEAK_ENTER_FIELD": "11",
        "BATTLE_START_TIMEOUT": "45",
    })
    for i in range(1, MAX_TRIES + 1):
        outfile = os.path.join(WORK, "test_119049465_6v6_try%d.txt" % i)
        log("第 %d/%d 次尝试 → %s" % (i, MAX_TRIES, os.path.basename(outfile)))
        with open(outfile, "w", encoding="utf-8") as fh:
            rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "flash_bot.py"),
                                 UID, "2", "11", "300"],
                                stdout=fh, stderr=subprocess.STDOUT, env=env,
                                cwd=WORK, timeout=600).returncode
        text = read_text(outfile)
        matched = "匹配成功" in text
        rejected = "匹配被拒" in text
        started = ("S2C 2503" in text) or ("战斗结束" in text)
        started = started or ("2505" in text)
        log("  结果: exit=%d 匹配=%s 被拒=%s 开战=%s"
            % (rc, matched, rejected, started))
        if started:
            log("  ✅ 6v6 开战成功，停止重试")
            return 0
        if rejected or rc == 6:
            log("  ✗ 匹配被拒（6v6 未开放/资格不足），停止")
            return 2
        time.sleep(15)
    log("N 次尝试均未开战（对手未完成 BP 或加载超时）")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
