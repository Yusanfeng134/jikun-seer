# -*- coding: utf-8 -*-
"""等到指定时间后启动 119 实战测试（3 局），全程记录到 wait_live119.log。"""
import subprocess
import sys
import time

TARGET = sys.argv[1] if len(sys.argv) > 1 else "19:31"
LOG = r"E:\seer研究室\work\wait_live119.log"
LIVE_LOG = r"E:\seer研究室\work\live_test_v101.log"


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main():
    hh, mm = [int(x) for x in TARGET.split(":")]
    while True:
        now = time.localtime()
        target = time.mktime((now.tm_year, now.tm_mon, now.tm_mday,
                              hh, mm, 5, 0, 0, -1))
        wait = target - time.time()
        if wait <= 0:
            break
        w("等待到 %s 后开测（还需 %.0f 秒）" % (TARGET, wait))
        time.sleep(min(wait, 120))
    w("开始 119 实战连打（3 局）")
    p = subprocess.run([sys.executable, "-X", "utf8", "-u",
                        r"E:\seer研究室\work\live_test.py", "3", "900",
                        "119049465"],
                       cwd=r"E:\seer研究室\work", timeout=1200)
    w("live_test 退出码=%s" % p.returncode)
    tail = ""
    try:
        with open(LIVE_LOG, encoding="utf-8", errors="replace") as fh:
            tail = "".join(fh.readlines()[-25:])
    except OSError:
        pass
    w("===== live_test 尾部 =====\n" + tail)
    return 0


if __name__ == "__main__":
    from pathlib import Path  # noqa: F401
    sys.exit(main())
