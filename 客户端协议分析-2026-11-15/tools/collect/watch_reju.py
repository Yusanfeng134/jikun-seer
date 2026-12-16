# -*- coding: utf-8 -*-
"""静默观察器：记录重聚跑 916411792 的战报与我们的活动，不干预任何进程。

用法：python watch_reju.py --minutes 20
"""
import argparse
import glob
import os
import time

REC = r"E:\seer研究室\seer_cfg\user\巅峰记录"
UID = "916411792"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    seen = set()
    # 已有文件先记为已见（只看新增）
    for f in glob.glob(os.path.join(REC, "*.txt")):
        seen.add(os.path.basename(f))
    print("[%s] 开始观察（只看新增战报，只关注 uid=%s）"
          % (time.strftime("%H:%M:%S"), UID), flush=True)
    t0 = time.time()
    cnt = {"win": 0, "lose": 0, "draw": 0}
    while time.time() - t0 < a.minutes * 60:
        time.sleep(5)
        try:
            files = sorted(glob.glob(os.path.join(REC, "*.txt")),
                           key=os.path.getmtime)
        except OSError:
            continue
        for f in files:
            b = os.path.basename(f)
            if b in seen:
                continue
            seen.add(b)
            if UID not in b:
                continue                      # 只看 916411792 的
            t = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(f)))
            if "胜利" in b:
                cnt["win"] += 1
                tag = "胜"
            elif "失败" in b:
                cnt["lose"] += 1
                tag = "负"
            else:
                cnt["draw"] += 1
                tag = "平"
            print("[%s] 新战报 %s  对手=%s  累计 %d胜%d负%d平"
                  % (t, tag, b.replace(UID, "<uid>")[:40],
                     cnt["win"], cnt["lose"], cnt["draw"]), flush=True)
    print("[%s] 观察结束：%s 共 %d 局（%d胜%d负%d平）"
          % (time.strftime("%H:%M:%S"), UID,
             sum(cnt.values()), cnt["win"], cnt["lose"], cnt["draw"]), flush=True)


if __name__ == "__main__":
    main()
