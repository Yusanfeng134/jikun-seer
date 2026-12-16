# -*- coding: utf-8 -*-
"""905 晚间 6v6 自动验证（等 20:00 窗口）。

流程：
1. 每 10 分钟探测 6v6 入口（45137 field=2，进面板后直接关连接，不匹配不取消）；
2. 入口开放后分块跑 6v6（每块 4 局，块间休息 120 秒，目标 8 局）；
3. 汇总写 work/长测_6v6_905_汇总.log。
"""
import os
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
for _p in (WORK, r"C:\pktcap", r"C:\pktcap\client"):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)

UID = 905768094
TARGET = 8
BLOCK = 4
DEADLINE = "22:45"
LOG = os.path.join(WORK, "长测_6v6_905_汇总.log")
BLOCK_LOG = os.path.join(WORK, "live_test_905_6v6_long.log")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def past_deadline():
    now = time.localtime()
    hh, mm = [int(x) for x in DEADLINE.split(":")]
    return (now.tm_hour, now.tm_min) >= (hh, mm)


def probe_6v6():
    import token_import as TI
    import flash_bot as FB
    ok, _m = TI.import_token(str(UID))
    if not ok:
        log("token 不可用")
        return False
    bot = FB.FlashBot(UID, 2, 2)      # mode=2 field=2 -> 6v6
    try:
        bot.connect()
        r = bot.enter_peak_session()
        try:
            bot.sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
        return bool(r)
    except Exception as e:  # noqa: BLE001
        log("6v6 探测异常: %r" % (str(e)[:90],))
        return False


def read_games():
    try:
        txt = open(BLOCK_LOG, encoding="utf-8", errors="replace").read()
    except OSError:
        return []
    return re.findall(r"\[STAT\] 本局记录 进巅峰=\S+ 匹配=\S+ 回合=(\S+) 结果=(\S+)", txt)


def run_blocks():
    done = wins = losses = 0
    rounds = []
    disconnects = rejected = 0
    t0 = time.time()
    while done < TARGET and time.time() - t0 < 3.0 * 3600:
        need = min(BLOCK, TARGET - done)
        env = dict(os.environ)
        env.update({
            "FLASH_TEST_SOURCE": "1",
            "FLASH_MODE": "2",
            "FLASH_FIELD": "2",
            "PEAK_MAX_PER_HOUR": "10",
            "PEAK_MIN_GAP": "120",
            "FLASH_INTER_GAME_DELAY": "20",
            "FLASH_TEST_LOG": BLOCK_LOG,
            "PEAK_RATE_FILE": os.path.join(WORK, "rate_905_6v6_long.json"),
        })
        try:
            os.remove(env["PEAK_RATE_FILE"])
        except OSError:
            pass
        log("6v6 第 %d-%d 局开始" % (done + 1, done + need))
        try:
            subprocess.run([sys.executable, "-X", "utf8", "-u",
                            os.path.join(WORK, "live_test.py"), str(need),
                            "2400", str(UID)], cwd=WORK, env=env, timeout=3000)
        except Exception as e:  # noqa: BLE001
            log("本块异常: %r" % (str(e)[:100],))
        games = read_games()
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
        log("6v6 累计 %d 局：胜 %d / 负 %d / 异常 %d | 断线 %d | 匹配被拒 %d"
            % (done, wins, losses, done - wins - losses, disconnects, rejected))
        if done < TARGET:
            time.sleep(120)
    avg = sum(rounds) / len(rounds) if rounds else 0
    log("=== 6v6 验证结束：%d 局，胜 %d / 负 %d / 异常 %d，平均回合 %.1f，"
        "断线 %d，匹配被拒 %d ==="
        % (done, wins, losses, done - wins - losses, avg, disconnects, rejected))


def main():
    log("=== 905 晚间 6v6 验证启动（截止 %s）===" % DEADLINE)
    while not past_deadline():
        if probe_6v6():
            log("6v6 入口已开放，开始分块验证")
            run_blocks()
            return 0
        log("6v6 入口未开放，10 分钟后再试")
        time.sleep(600)
    log("到达截止时间，停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
