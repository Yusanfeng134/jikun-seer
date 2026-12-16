# -*- coding: utf-8 -*-
"""AB 对照实验：同一账号、同一时段，逐个开关变量，测量匹配耗时。

目的：找出到底哪个帧/配置能缩减匹配时间。

用法：
    python ab_match_test.py --slot seer_auth_2 --rounds 3 --observe 150

每组配置跑 N 次"进队→首局"，记录耗时，最后输出对比表。
任何一次断开立刻记录并跳到下一组，不叠加。
"""
import argparse
import json
import os
import sys
import time

COLLECT = r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect"
sys.path.insert(0, COLLECT)
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")

# 实验组：只改一个变量
GROUPS = [
    ("A_baseline", {"enter_burst": False, "queue_keepalive": False,
                    "match_burst": 0}, "基线：无保活无burst"),
    ("B_keepalive", {"enter_burst": False, "queue_keepalive": True,
                     "match_burst": 0}, "只开保活"),
    ("C_burst", {"enter_burst": False, "queue_keepalive": False,
                 "match_burst": 2}, "只开burst"),
    ("D_enterburst", {"enter_burst": True, "queue_keepalive": False,
                      "match_burst": 0}, "只开进队连发"),
    ("E_all", {"enter_burst": True, "queue_keepalive": True,
               "match_burst": 2}, "全开"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", default="seer_auth_2")
    ap.add_argument("--mode", type=int, default=1, choices=(1, 2))
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--observe", type=float, default=150,
                    help="每组最多观察多少秒")
    ap.add_argument("--groups", default="",
                    help="只跑指定组，逗号分隔，如 A_baseline,C_burst")
    a = ap.parse_args()

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    import secure_store
    import config
    from peak_runner import PeakRunner

    cap = os.path.join(os.path.dirname(os.path.dirname(COLLECT)), "capture")
    prefix = os.path.join(cap, a.slot)

    groups = GROUPS
    if a.groups:
        want = set(x.strip() for x in a.groups.split(","))
        groups = [g for g in GROUPS if g[0] in want]

    results = {}
    for gname, gcfg, gdesc in groups:
        log("=" * 64)
        log("组 %s：%s" % (gname, gdesc))
        times = []
        for r in range(a.rounds):
            cfg = secure_store.load(path=prefix) or {}
            if not (cfg.get("refresh_token") and cfg.get("uid")):
                log("凭据失效，终止")
                break
            cfg["_file"] = prefix + ".enc"

            base = {"init_mode": "slim", "match_resend_sec": 60,
                    "queue_keepalive_sec": 2, "queue_ka_burst": 3,
                    "map_ack": False}
            base.update(gcfg)
            config.save(base)

            ev = {"join": None, "battle": None, "drop": False}

            def rlog(m, ev=ev):
                if "[第%d次]" % (r + 1) in "":
                    pass
                if "S2C 45137 进巅峰确认" in m and ev["join"] is None:
                    ev["join"] = time.time()
                if "S2C 2504 战斗开始" in m and ev["battle"] is None:
                    ev["battle"] = time.time()
                if ("连接断开" in m) or ("10053" in m):
                    if "初始化帧" not in m:
                        ev["drop"] = True

            log("[第 %d/%d 次] %s" % (r + 1, a.rounds, gname))
            runner = PeakRunner(log=rlog, mode=a.mode, cfg=cfg)
            if not runner.start():
                log("  启动被拒绝")
                break
            t_end = time.time() + a.observe
            while time.time() < t_end:
                time.sleep(2)
                if ev["battle"] or ev["drop"]:
                    break
                if not runner.running:
                    break
            runner.stop()

            if ev["battle"] and ev["join"]:
                dt = ev["battle"] - ev["join"]
                times.append(dt)
                log("  ✅ 匹配耗时 %.0f 秒" % dt)
            elif ev["drop"]:
                log("  ❌ 断开")
            else:
                times.append(float(a.observe))
                log("  ⏱  超时未匹配（按 %d 秒计）" % a.observe)
            time.sleep(8)

        if times:
            avg = sum(times) / len(times)
            results[gname] = times
            log("组 %s 平均 %.0f 秒（样本 %s）"
                % (gname, avg, ", ".join("%.0f" % t for t in times)))
        time.sleep(20)   # 组间冷却，避免叠加

    config.save({"enter_burst": False, "queue_keepalive": False,
                 "match_burst": 0})
    log("已恢复默认配置")

    log("=" * 64)
    log("AB 对照汇总：")
    for g in [x[0] for x in groups]:
        if g in results:
            t = results[g]
            log("  %-14s 平均 %.0f 秒  样本 %s"
                % (g, sum(t) / len(t), ", ".join("%.0f" % x for x in t)))
        else:
            log("  %-14s （无有效样本）" % g)
    return 0


if __name__ == "__main__":
    sys.exit(main())
