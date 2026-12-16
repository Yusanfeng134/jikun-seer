# -*- coding: utf-8 -*-
"""23:55 冷却后单次 6v6 验证（619 优先，不重复探测）。

规则：
1. 若官方客户端 Seer.exe 在运行 → 放弃（避免顶号），写日志说明；
2. 跑 919 6v6 五局（field=2）；
3. 若匹配仍被拒 → 记录并停止，不重试（避免惩罚叠加）。
"""
import os
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
LOG = os.path.join(WORK, "auto_6v6_later.log")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def official_running():
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Seer.exe"],
                             capture_output=True, text=True,
                             encoding="gbk", errors="replace", timeout=10).stdout or ""
        return "Seer.exe" in out
    except Exception:  # noqa: BLE001
        return False


def main():
    time.sleep(3600)          # 冷却 1 小时
    log("=== 6v6 冷却结束，开始单次验证 ===")
    if official_running():
        log("官方客户端仍在运行 → 跳过（避免顶号）")
        return 0
    env = dict(os.environ)
    env.update({
        "FLASH_TEST_SOURCE": "1",
        "FLASH_MODE": "2",
        "FLASH_FIELD": "2",
        "PEAK_MAX_PER_HOUR": "15",
        "PEAK_MIN_GAP": "90",
        "FLASH_TEST_LOG": os.path.join(WORK, "live_test_919_6v6_late.log"),
        "PEAK_RATE_FILE": os.path.join(WORK, "rate_919_6v6_late.json"),
    })
    try:
        os.remove(env["PEAK_RATE_FILE"])
    except OSError:
        pass
    subprocess.run([sys.executable, "-X", "utf8", "-u",
                    os.path.join(WORK, "live_test.py"), "5", "1200", "919067599"],
                   cwd=WORK, env=env)
    try:
        txt = open(os.path.join(WORK, "live_test_919_6v6_late.log"),
                   encoding="utf-8", errors="replace").read()
    except OSError:
        txt = ""
    import re
    log("匹配成功 %d 次 / 匹配被拒 %d 次"
        % (len(re.findall("匹配成功", txt)), len(re.findall("匹配被拒", txt))))
    games = re.findall(r"\[STAT\] 本局记录 进巅峰=\S+ 匹配=\S+ 回合=(\S+) 结果=(\S+)", txt)
    log("完成局数 %d" % len(games))
    for r, w in games:
        log("  回合=%s 结果=%s" % (r, w))
    return 0


if __name__ == "__main__":
    sys.exit(main())
