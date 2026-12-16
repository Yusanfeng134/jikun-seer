"""互配联调：启动多账号协调器，观察同步排队与内配结果。

用法：
    python run_multi.py --coop --mode 2 --seconds 900
      --coop     互配实验：所有号同时进队（Barrier），验证能否内配
      --stagger  日常多号散布：进队随机错峰（与 --coop 互斥）

前提：至少 2 个**独立 uid** 的凭据（seer_auth.enc / seer_auth_2.enc ...）。
      同一 uid 的多份副本会被自动去重，不会当成两个号。
"""

import argparse
import sys
import time

sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")

import multi_runner  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", type=int, default=1, choices=(1, 2))
    ap.add_argument("--seconds", type=float, default=300)
    ap.add_argument("--coop", action="store_true", help="互配：同时进队")
    ap.add_argument("--stagger", action="store_true", help="错峰（与 --coop 互斥）")
    ap.add_argument("--co-server", dest="co_server", action="store_true",
                    help="所有号锁同一台游戏服（互配实验推荐，排除分片变量）")
    a = ap.parse_args()

    if a.coop and a.stagger:
        print("--coop 与 --stagger 不能同时用", flush=True)
        return 2

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    auths = multi_runner.find_auths(log=log)
    log("发现独立账号: %d" % len(auths))
    for p in auths:
        log("   %s uid=%s" % (str(p.get("_file", "")).split("\\")[-1], p.get("uid")))
    if len(auths) < 2:
        log("⚠ 只有 %d 个独立账号，无法互配。先抓第二账号："
            "python grab_account.py --slot 2" % len(auths))
        return 3

    mgr = multi_runner.MultiManager(mode=a.mode, log=log)
    n = mgr.start(barrier=a.coop, stagger=a.stagger, co_server=a.co_server)
    log("多开已启动：%d 个账号（%s）"
        % (n, "互配同时进队" if a.coop else ("错峰" if a.stagger else "默认")))
    if n < 2:
        mgr.stop()
        return 3
    try:
        t0 = time.time()
        while time.time() - t0 < a.seconds:
            time.sleep(10)
            st = mgr.stats()
            log("进度: " + "  ".join(
                "#%d %s %d胜%d负 %s" % (x["account"], x.get("state", ""),
                                        x["wins"], x["losses"],
                                        ("★内配%d" % x["inner"]) if x.get("inner") else "")
                for x in st))
    finally:
        mgr.stop()
        log("已停止")
        for x in mgr.stats():
            log("汇总 #%d %d胜%d负 内配=%s"
                % (x["account"], x["wins"], x["losses"], x.get("inner")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
