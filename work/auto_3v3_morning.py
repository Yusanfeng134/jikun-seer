# -*- coding: utf-8 -*-
"""3v3 早间自动测试：等入口开放（45137 接受）后，用 905768094 跑 10 局稳定性测试。

用法: python auto_3v3_morning.py [截止HH:MM]
- 每 5 分钟探测一次 3v3 入口（只进面板，不匹配、不取消）；
- 入口开放 → 跑 live_test 10 局（v1.0.44，标准档参数）→ 输出结果。
"""
import os
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
for _p in (WORK, r"C:\pktcap", r"C:\pktcap\client"):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)

DEADLINE = sys.argv[1] if len(sys.argv) > 1 else "11:30"
UID = 905768094
LOG = os.path.join(WORK, "auto_3v3_morning.log")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def past_deadline():
    now = time.localtime()
    hh, mm = [int(x) for x in DEADLINE.split(":")]
    return (now.tm_hour, now.tm_min) >= (hh, mm)


def probe():
    import token_import as TI
    import flash_bot as FB
    ok, _msg = TI.import_token(str(UID))
    if not ok:
        log("token 不可用")
        return False
    bot = FB.FlashBot(UID, 1, 1)
    try:
        bot.connect()
        r = bot.enter_peak_session()
        try:
            bot.sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
        return bool(r)
    except Exception as e:  # noqa: BLE001
        log("探测异常: %r" % (str(e)[:80],))
        return False


def main():
    log("3v3 早间自动测试启动，截止 %s，账号 %d" % (DEADLINE, UID))
    while not past_deadline():
        if probe():
            log("3v3 入口已开放，开始 10 局测试")
            env = dict(os.environ)
            env.update({
                "FLASH_TEST_SOURCE": "1",
                "FLASH_MODE": "1",
                "FLASH_FIELD": "1",
                "PEAK_MAX_PER_HOUR": "15",
                "PEAK_MIN_GAP": "60",
                "FLASH_TEST_LOG": os.path.join(WORK, "live_test_905_3v3.log"),
                "PEAK_RATE_FILE": os.path.join(WORK, "rate_905_3v3.json"),
            })
            try:
                os.remove(env["PEAK_RATE_FILE"])
            except OSError:
                pass
            subprocess.run([sys.executable, "-X", "utf8", "-u",
                            os.path.join(WORK, "live_test.py"), "10", "1800",
                            str(UID)], cwd=WORK, env=env)
            import re
            try:
                txt = open(os.path.join(WORK, "live_test_905_3v3.log"),
                           encoding="utf-8", errors="replace").read()
            except OSError:
                txt = ""
            games = re.findall(r"\[STAT\] 本局记录 进巅峰=\S+ 匹配=\S+ 回合=(\S+) 结果=(\S+)", txt)
            w = sum(1 for _r, _x in games if "胜" in _x)
            l = sum(1 for _r, _x in games if "负" in _x)
            log("3v3 完成 %d 局：胜 %d / 负 %d / 异常 %d"
                % (len(games), w, l, len(games) - w - l))
            log("匹配成功 %d 次 / 断线 %d 次"
                % (len(re.findall("匹配成功", txt)),
                   len(re.findall("连接已断开", txt))))
            return 0
        log("入口未开放，5 分钟后再试")
        time.sleep(300)
    log("到达截止时间，停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
