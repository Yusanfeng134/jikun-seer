# -*- coding: utf-8 -*-
"""905 五十局长测：分块运行 + 掉线自动重启（v1.0.51）。

- 每块 8 局（live_test），块间休息 90 秒；
- 累计达到 50 局或超过 6 小时停止；
- 节奏：每小时 ≤15 局、最短 120 秒、局间额外 25 秒（降低服务器风控概率）；
- 结果汇总写 work/长测_567_6v6_汇总.log。
"""
import os
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
UID = 567064556
TARGET = 8
BLOCK = 3
MAX_HOURS = 2.0
LOG = os.path.join(WORK, "长测_567_6v6_汇总.log")
BLOCK_LOG = os.path.join(WORK, "live_test_567_6v6_long.log")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def read_block():
    try:
        txt = open(BLOCK_LOG, encoding="utf-8", errors="replace").read()
    except OSError:
        return []
    return re.findall(r"\[STAT\] 本局记录 进巅峰=\S+ 匹配=\S+ 回合=(\S+) 结果=(\S+)", txt)


def main():
    t_start = time.time()
    done = 0
    wins = 0
    losses = 0
    rounds = []
    disconnects = 0
    rejected = 0
    log("=== 567 6v6 长测启动（分块 %d 局，目标 %d 局）===" % (BLOCK, TARGET))
    while done < TARGET and time.time() - t_start < MAX_HOURS * 3600:
        need = min(BLOCK, TARGET - done)
        env = dict(os.environ)
        env.update({
            "FLASH_TEST_SOURCE": "1",
            "FLASH_MODE": "2",
            "FLASH_FIELD": "2",
            "PEAK_MAX_PER_HOUR": "10",
            "PEAK_MIN_GAP": "150",
            "FLASH_INTER_GAME_DELAY": "30",
            "FLASH_TEST_LOG": BLOCK_LOG,
            "PEAK_RATE_FILE": os.path.join(WORK, "rate_567_6v6_long.json"),
        })
        try:
            os.remove(env["PEAK_RATE_FILE"])
        except OSError:
            pass
        log("开始第 %d-%d 局" % (done + 1, done + need))
        try:
            subprocess.run([sys.executable, "-X", "utf8", "-u",
                            os.path.join(WORK, "live_test.py"), str(need),
                            "900", str(UID)], cwd=WORK, env=env, timeout=1500)
        except Exception as e:  # noqa: BLE001
            log("本块异常: %r" % (str(e)[:100],))
        games = read_block()
        log("本块完成 %d 局" % len(games))
        for r, res in games:
            done += 1
            rounds.append(int(r))
            if "胜" in res:
                wins += 1
            elif "负" in res:
                losses += 1
        try:
            txt = open(BLOCK_LOG, encoding="utf-8", errors="replace").read()
            disconnects += len(re.findall("连接已断开", txt))
            rejected += len(re.findall("匹配被拒", txt))
        except OSError:
            pass
        log("累计 %d 局：胜 %d / 负 %d / 异常 %d | 断线 %d | 匹配被拒 %d"
            % (done, wins, losses, done - wins - losses, disconnects, rejected))
        if done < TARGET:
            log("休息 90 秒…")
            time.sleep(90)
    avg = sum(rounds) / len(rounds) if rounds else 0
    log("=== 长测结束：%d 局，胜 %d / 负 %d / 异常 %d，平均回合 %.1f，"
        "断线 %d，匹配被拒 %d，耗时 %.1f 小时 ==="
        % (done, wins, losses, done - wins - losses, avg, disconnects, rejected,
           (time.time() - t_start) / 3600.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
