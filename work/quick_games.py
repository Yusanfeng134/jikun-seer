# -*- coding: utf-8 -*-
"""快速多局：每局用独立 daemon（login→1局→退出），聚合 battle 结果。
用法: python quick_games.py [局数] [截止HH:MM]
"""
import re
import subprocess
import sys
import time

WORK = r"E:\seer研究室\work"
LIVE = WORK + r"\live_test_v101.log"
OUT = WORK + r"\quick_games.log"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 5
DEADLINE = sys.argv[2] if len(sys.argv) > 2 else "22:58"
UID = "919067599"

fh = open(OUT, "w", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def parse_result():
    try:
        txt = open(LIVE, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    reasons = re.findall(r"result=\{[^}]*reason.:\s*(\d+)[^}]*roundNum.:\s*(\d+)[^}]*won.:\s*(True|False)", txt)
    if not reasons:
        return None
    reason, rounds, won = reasons[-1]
    invalids = len(re.findall(r"判定技能 [0-9A-F]+ 无效", txt))
    return {"reason": int(reason), "rounds": int(rounds),
            "won": won == "True", "invalid": invalids}


def main():
    results = []
    for i in range(1, N + 1):
        now = time.localtime()
        hh, mm = [int(x) for x in DEADLINE.split(":")]
        if (now.tm_hour, now.tm_min) >= (hh, mm):
            w("到达截止时间")
            break
        w("== 第 %d 局（独立会话） ==" % i)
        try:
            subprocess.run([sys.executable, "-X", "utf8", "-u",
                            WORK + r"\live_test.py", "1", "260", UID],
                           cwd=WORK, timeout=320,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:  # noqa: BLE001
            w("  运行异常: %r" % (str(e)[:80],))
        r = parse_result()
        if r:
            w("  结果: %s %d回合 reason=%d 无效=%d"
              % ("胜" if r["won"] else "负", r["rounds"], r["reason"], r["invalid"]))
            results.append(r)
        else:
            w("  本局无有效结果（中止），继续")
        time.sleep(3)
    wins = sum(1 for r in results if r["won"])
    bad = sum(1 for r in results if r["reason"] == 2)
    w("== 汇总: %d 局 胜 %d 负 %d, reason=2 次数=%d =="
      % (len(results), wins, len(results) - wins, bad))
    for r in results:
        w("  %s %d回合 reason=%d" % ("胜" if r["won"] else "负", r["rounds"], r["reason"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
