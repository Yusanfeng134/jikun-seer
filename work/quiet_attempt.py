# -*- coding: utf-8 -*-
"""静置一段时间后单次尝试登录+连打（等待服务器释放顶号会话）。"""
import subprocess
import sys
import time

LOG = r"E:\seer研究室\work\quiet_attempt.log"
WAIT = int(sys.argv[1]) if len(sys.argv) > 1 else 900


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main():
    log("静置 %d 秒，等待账号会话释放…" % WAIT)
    time.sleep(WAIT)
    log("开始单次登录尝试")
    p = subprocess.run([sys.executable, "-X", "utf8", "-u",
                        r"E:\seer研究室\work\retry_live_test.py"],
                       cwd=r"E:\seer研究室\work", capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=1500)
    log("retry 退出码=%s" % p.returncode)
    tail = ""
    try:
        with open(r"E:\seer研究室\work\live2_test.log", encoding="utf-8",
                  errors="replace") as fh:
            tail = "".join(fh.readlines()[-12:])
    except OSError:
        pass
    log("live2 尾部:\n" + tail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
