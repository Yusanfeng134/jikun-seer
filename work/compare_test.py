# -*- coding: utf-8 -*-
"""对照测试：单号 5 局 → 6v6 2 局 → 并行 5+5 局。全部源码模式，不动 GUI。"""
import os
import re
import subprocess
import sys

WORK = r"E:\seer研究室\work"
PY = sys.executable


def run(label, args, env_extra, timeout=1500):
    print("\n===== %s =====" % label, flush=True)
    env = os.environ.copy()
    env.update(env_extra)
    env["FLASH_TEST_SOURCE"] = "1"
    try:
        subprocess.run([PY, "-X", "utf8", "-u"] + args, cwd=WORK, env=env,
                       timeout=timeout)
    except Exception as e:  # noqa: BLE001
        print("run error:", repr(e)[:150], flush=True)


def summarize_live(label):
    p = os.path.join(WORK, "live_test_v101.log")
    try:
        txt = open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        print(label, "no log", flush=True)
        return
    games = re.findall(
        r"\[STAT\] 本局记录 进巅峰=(\S+) 匹配=(\S+) 回合=(\S+) 结果=(\S+)", txt)
    wins = sum(1 for g in games if "胜" in g[3])
    print("%s: 局数=%d 胜=%d 负=%d" % (label, len(games), wins, len(games) - wins),
          flush=True)
    for g in games:
        print("   回合=%s 结果=%s" % (g[2], g[3]), flush=True)


def summarize_parallel(label):
    p = os.path.join(WORK, "multi_test.log")
    try:
        txt = open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return
    print("\n%s 汇总行:" % label, flush=True)
    for line in txt.splitlines():
        if "完成" in line or "汇总" in line:
            print("  " + line[:200], flush=True)


def main():
    print("对照测试开始", flush=True)
    run("单号 5 局(3v3) 567064556",
        ["live_test.py", "5", "900", "567064556"], {})
    summarize_live("单号-3v3")
    run("6v6 2 局 567064556",
        ["live_test.py", "2", "600", "567064556"],
        {"FLASH_MODE": "2", "FLASH_FIELD": "11"})
    summarize_live("6v6")
    run("并行 5+5 局(3v3) 919+567064556",
        ["multi_test.py", "5", "919067599", "567064556"], {})
    summarize_parallel("并行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
