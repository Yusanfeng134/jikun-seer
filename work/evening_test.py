# -*- coding: utf-8 -*-
"""晚间自动探测：每 10 分钟用正确载荷试一次 45137（3v3），
一旦入口开放立即连打 3 局并记录结果，直到指定截止时间。

用法: python evening_test.py [截止 HH:MM] [账号UID]
"""
import json
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
EXE = WORK + r"\dist\SeerPeakClient\SeerPeakClient.exe"
LOG = WORK + r"\evening_test.log"
UID = int(sys.argv[2]) if len(sys.argv) > 2 else 919067599
DEADLINE = sys.argv[1] if len(sys.argv) > 1 else "23:00"

sys.path.insert(0, WORK)
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import token_import as TI  # noqa: E402


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def probe_entry(uid):
    """用正确 8 字节载荷尝试进巅峰；返回 (ok, detail)。"""
    import flash_bot as FB
    ok, msg = TI.import_token(str(uid))
    if not ok:
        return False, "token 失败: %s" % str(msg)[:60]
    bot = FB.FlashBot(uid, 1, 1)
    try:
        bot.connect()
        bot.peak_preheat()
        time.sleep(0.4)
        bot.send(45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
        ack = None
        other = []
        closed = False
        t0 = time.time()
        while time.time() - t0 < 12:
            frames, closed = bot.read_frames(0.4)
            for c, b in frames:
                if c == 45137:
                    ack = b.hex()
                else:
                    other.append((c, len(b)))
            if ack or closed:
                break
        if ack:
            return True, "45137 回执=%s frames=%s" % (ack, other[:4])
        return False, "无回执 frames=%s closed=%s" % (other[:5], closed)
    except Exception as e:  # noqa: BLE001
        return False, "异常 %r" % (str(e)[:100],)
    finally:
        try:
            bot.close()
        except Exception:  # noqa: BLE001
            pass


def run_live(uid):
    import shutil
    ud = WORK + r"\dist\SeerPeakClient\userdata"
    os.makedirs(ud, exist_ok=True)
    src = WORK + r"\cred_%d_fresh.json" % uid
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(ud, "cred_%d_fresh.json" % uid))
    try:
        os.remove(os.path.join(ud, "peak_rate.json"))
    except OSError:
        pass
    w("入口已开放 → 启动 20 局连打")
    try:
        p = subprocess.run([sys.executable, "-X", "utf8", "-u",
                            WORK + r"\live_test.py", "20", "3600", str(uid)],
                           cwd=WORK, timeout=1200)
        w("live_test 退出码=%s" % p.returncode)
    except Exception as e:  # noqa: BLE001
        w("live_test 异常: %r" % (str(e)[:120],))
    try:
        with open(WORK + r"\live_test_v101.log", encoding="utf-8",
                  errors="replace") as fh:
            tail = "".join(fh.readlines()[-35:])
        w("===== live_test 尾部 =====\n" + tail)
    except OSError:
        pass


def main():
    hh, mm = [int(x) for x in DEADLINE.split(":")]
    while True:
        now = time.localtime()
        if (now.tm_hour, now.tm_min) >= (hh, mm):
            w("到达截止时间 %s，结束探测" % DEADLINE)
            return 1
        w("== 探测 45137（uid=%d）==" % UID)
        ok, detail = probe_entry(UID)
        w("结果: %s | %s" % ("开放" if ok else "仍关闭", detail))
        if ok:
            run_live(UID)
            return 0
        time.sleep(600)


if __name__ == "__main__":
    sys.exit(main())
