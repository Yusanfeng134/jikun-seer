# -*- coding: utf-8 -*-
"""统计今日新号日志：reason 分布 / 安全认输 / 空回执 / 赛前回血 / 换宠确认。"""
import glob
import os
import re
import time

WORK = r"E:\seer研究室\work"
uid = "119049465"
today = time.strftime("%Y-%m-%d")
start = time.mktime(time.strptime(today + " 00:00:00", "%Y-%m-%d %H:%M:%S"))
files = [f for f in glob.glob(os.path.join(WORK, "test_%s_*.txt" % uid))
         if os.path.getmtime(f) >= start]
print("日志:", [os.path.basename(f) for f in files])

reasons = {}
safety = empty = heal = switch_ok = switch_fail = 0
wins = losses = 0
rounds = []
for f in files:
    raw = open(f, "rb").read()
    if raw.startswith(b"\xff\xfe"):
        s = raw.decode("utf-16", errors="replace")
    else:
        s = raw.decode("utf-8", errors="replace")
    for m in re.finditer(r"reason': (\d+)", s):
        r = m.group(1)
        reasons[r] = reasons.get(r, 0) + 1
    safety += s.count("安全认输")
    empty += s.count("空回执")
    heal += s.count("[HEAL] 赛前检查")
    switch_ok += s.count("换宠确认（S2C 2407）")
    switch_fail += s.count("换宠连续被拒")
    for m in re.finditer(r"本局记录.*?回合=(\d+) 结果=(.)", s):
        rounds.append(int(m.group(1)))
        if m.group(2) == "胜":
            wins += 1
        elif m.group(2) == "负":
            losses += 1

print("reason 分布:", reasons)
print("安全认输:", safety, " 空回执:", empty, " 赛前回血检查:", heal)
print("换宠确认成功:", switch_ok, " 换宠连续被拒:", switch_fail)
print("带回合记录: 胜 %d 负 %d  回合=%s" % (wins, losses, rounds))
