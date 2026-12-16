# -*- coding: utf-8 -*-
"""窗口自动验证：定时探测巅峰入口，开放后自动跑 10 局 + 复盘报告。

用法: python auto_validate.py [截止HH:MM] [每账号局数]
日志: work/auto_validate.log
"""
import os
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
for _p in (WORK, r"C:\pktcap", r"C:\pktcap\client"):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)

DEADLINE = sys.argv[1] if len(sys.argv) > 1 else "23:30"
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 10
LOG = os.path.join(WORK, "auto_validate.log")
ACCOUNTS = ["919067599", "567064556", "918384667", "926097051"]
fh = open(LOG, "a", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


_TARGET = None


def _target_ts():
    global _TARGET
    if _TARGET is None:
        import datetime
        hh, mm = [int(x) for x in DEADLINE.split(":")]
        now = datetime.datetime.now()
        tgt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if tgt <= now:
            tgt += datetime.timedelta(days=1)
        _TARGET = tgt
    return _TARGET


def past_deadline():
    import datetime
    return datetime.datetime.now() >= _target_ts()


def import_token(uid):
    import token_import as TI
    try:
        ok, msg = TI.import_token(uid)
    except Exception as e:  # noqa: BLE001
        ok, msg = False, repr(e)[:80]
    return ok, str(msg)


def probe(uid):
    """返回 True=入口开放（45137 已接受）。"""
    import flash_bot as FB
    try:
        bot = FB.FlashBot(int(uid), 1, 1)
        bot.connect()
        try:
            r = bot.enter_peak_session()
        finally:
            try:
                bot.safe_abort(queued=False, reason="probe")
            except Exception:  # noqa: BLE001
                pass
            try:
                bot.sess.sock.close()
            except Exception:  # noqa: BLE001
                pass
        return bool(r)
    except Exception as e:  # noqa: BLE001
        w("探测 %s 异常: %r" % (uid, str(e)[:80]))
        return False


def run_validation(uid):
    w("=== 窗口开放，开始验证 %s（%d 局）===" % (uid, ROUNDS))
    env = os.environ.copy()
    env["FLASH_TEST_SOURCE"] = "1"
    env["PEAK_MAX_PER_HOUR"] = "25"
    env["PEAK_MIN_GAP"] = "60"
    try:
        subprocess.run([sys.executable, "-X", "utf8", "-u",
                        os.path.join(WORK, "live_test.py"), str(ROUNDS), "1800", uid],
                       cwd=WORK, env=env, timeout=2400)
    except Exception as e:  # noqa: BLE001
        w("对战异常: %r" % (str(e)[:100],))
    # 复盘
    try:
        subprocess.run([sys.executable, "-X", "utf8", "-u",
                        os.path.join(WORK, "battle_review.py")],
                       cwd=WORK, timeout=180)
        subprocess.run([sys.executable, "-X", "utf8", "-u",
                        os.path.join(WORK, "battle_replay.py")],
                       cwd=WORK, timeout=180)
    except Exception as e:  # noqa: BLE001
        w("复盘异常: %r" % (str(e)[:100],))
    # 汇总
    try:
        txt = open(os.path.join(WORK, "live_test_v101.log"),
                   encoding="utf-8", errors="replace").read()
        games = txt.count("本局记录 进巅峰")
        wins = txt.count("结果=胜")
        losses = txt.count("结果=负")
        w("验证完成：局数=%d 胜=%d 负=%d" % (games, wins, losses))
    except OSError:
        w("验证完成（日志读取失败）")
    w("报告目录: %s" % os.path.join(WORK, "战报"))


def main():
    w("自动验证启动：截止 %s，目标 %d 局" % (DEADLINE, ROUNDS))
    while not past_deadline():
        # 优先 919（官方登录后 token 才会有效）
        target = None
        for uid in ACCOUNTS:
            ok, msg = import_token(uid)
            w("token %s -> %s" % (uid, "OK" if ok else str(msg)[:50]))
            if ok:
                target = uid
                break
        if not target:
            w("无可用 token（需要官方登录一次 919）")
            time.sleep(1200)
            continue
        if probe(target):
            run_validation(target)
            return 0
        _gap = 3600 if time.localtime().tm_hour < 18 else 1200
        w("入口未开放（%s），%d 分钟后再试" % (target, _gap // 60))
        time.sleep(_gap)
    w("到达截止时间，停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
