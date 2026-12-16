"""多开管理：同一进程内跑多个账号（各自独立连接与规则引擎）。

凭据文件约定（`capture/` 目录下）：
    seer_auth.json       第 1 个账号
    seer_auth_2.json     第 2 个账号
    seer_auth_3.json     ...
每个文件内容：
    {"uid": "...", "duid": "...", "refresh_token": "...", "appid": "20210906002"}

用法（headless 调试）：
    python multi_runner.py --mode 2 --seconds 600
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

AUTH_DIR = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "capture")


def find_auths(dedup=True, log=None):
    """读取所有凭据文件，**按 uid 去重**。

    同一 uid 的多份副本（seer_auth.enc / seer_auth_3.enc / *.bak 等）
    绝不能当成两个账号跑——否则两个进程互相顶号，
    表现为"匹配不上、反复 1001 断线"（2026-11-19 事故根因）。
    """
    out = []
    for pat in ("seer_auth.json", "seer_auth_*.json",
                "seer_auth.enc", "seer_auth_*.enc"):
        out.extend(glob.glob(os.path.join(AUTH_DIR, pat)))
    # 排除备份文件（*.bak 不是独立账号，只是上一次保存的副本）
    out = [p for p in sorted(set(out)) if not p.endswith(".bak")]
    res = []
    seen_uids = {}
    for p in out:
        try:
            if p.endswith(".enc"):
                import secure_store
                d = secure_store.load(path=p[:-4]) or {}
            else:
                d = json.load(open(p, encoding="utf-8"))
            if not (d.get("refresh_token") and d.get("uid")):
                continue
            d["_file"] = p
            uid = str(d.get("uid"))
            if dedup and uid in seen_uids:
                if log:
                    log("跳过重复账号 uid=%s（%s 与 %s 是同一个号）"
                        % (uid, os.path.basename(p),
                           os.path.basename(seen_uids[uid]["_file"])))
                continue
            seen_uids[uid] = d
            res.append(d)
        except Exception:                            # noqa: BLE001
            pass
    return res


class MultiManager:
    def __init__(self, mode=2, log=print):
        self.mode = mode
        self.log = log
        self.runners = []
        self.threads = []

    def start(self, barrier=None, stagger=False, co_server=False):
        """启动多号。

        barrier=True/false: 是否用 Barrier 强同步一起进队（互配实验用 barrier）。
        stagger=True: 进队列随机错峰（日常多号散布用）。
        两者互斥：互配实验必须**同时**进队，错峰会让两个号错开、根本配不上。
        """
        from peak_runner import PeakRunner
        auths = find_auths(log=self.log)
        if not auths:
            self.log("没有找到账号凭据（capture/seer_auth*.json）")
            return 0
        if len(auths) < 2:
            self.log("⚠ 只有 %d 个【独立】账号，无法互配。"
                     "请先用 grab_account.py --slot N 抓第二账号。" % len(auths))
            return len(auths)
        self.log("发现 %d 个独立账号（已按 uid 去重），启动多开" % len(auths))
        for a in auths:
            self.log("  账号 uid=%s  文件=%s"
                     % (a.get("uid"), os.path.basename(a.get("_file", ""))))
        self_uids = set()
        for a in auths:
            try:
                self_uids.add(int(a["uid"]))
            except Exception:                        # noqa: BLE001
                pass
        import random as _rnd
        import threading as _th
        from seer_client import SERVER_CANDIDATES
        # 服务器分配：
        #   co_server=True  -> 所有号锁同一台（互配实验必须，否则可能被分到不同匹配池）
        #   stagger=False   -> 每号绑不同服（分片散布）
        #   stagger=True    -> 不绑定，走 last_server/自动
        self.server_pin = {}
        if co_server:
            srv = SERVER_CANDIDATES[0]
            for idx, a in enumerate(auths):
                a["preferred_server"] = [srv[0], srv[1]]
                self.server_pin[idx + 1] = "%s:%d" % (srv[0], srv[1])
            self.log("所有号锁定同一服务器 %s:%d（排除分片变量）" % (srv[0], srv[1]))
        elif not stagger:
            for idx, a in enumerate(auths):
                srv = SERVER_CANDIDATES[idx % len(SERVER_CANDIDATES)]
                a["preferred_server"] = [srv[0], srv[1]]
                self.server_pin[idx + 1] = "%s:%d" % (srv[0], srv[1])
        # 互配：必须用 Barrier 让所有号**同一时刻**进队
        self.barrier = _th.Barrier(len(auths)) if barrier else None
        for i, auth in enumerate(auths, 1):
            r = PeakRunner(log=lambda m, i=i: self.log("[账号%d] %s" % (i, m)),
                           mode=self.mode, self_uids=self_uids, cfg=auth)
            r.barrier = self.barrier
            r.queue_stagger = _rnd.uniform(3, 20) if stagger else 0.0
            if barrier:
                self.log("[账号%d] uid=%s 绑定 %s，将与其他号【同时】进队"
                         % (i, auth.get("uid"), self.server_pin.get(i, "自动")))
            else:
                self.log("[账号%d] uid=%s 绑定服务器 %s，进队错峰 %.0f 秒"
                         % (i, auth.get("uid"), self.server_pin.get(i, "?"),
                            r.queue_stagger))
            self.runners.append(r)
            t = threading.Thread(target=r.start, daemon=True)
            t.start()
            self.threads.append(t)
            time.sleep(_rnd.uniform(5, 10))   # 登录错峰 5–10 秒
        return len(auths)

    def stats(self):
        out = []
        for i, r in enumerate(self.runners, 1):
            w, l, d, rate = r.win_rate()
            out.append({"account": i, "wins": w, "losses": l, "draws": d,
                        "rate": round(rate, 1), "state": r.state,
                        "inner": getattr(r, "_inner", False)})
        return out

    def stop(self):
        for r in self.runners:
            try:
                r.stop()
            except Exception:                        # noqa: BLE001
                pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", type=int, default=2)
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--coop", action="store_true",
                    help="互配实验：所有号同时进队（Barrier），用于验证内配")
    ap.add_argument("--stagger", action="store_true",
                    help="进队随机错峰（日常多号散布，与 --coop 互斥）")
    args = ap.parse_args(argv)
    if args.coop and args.stagger:
        print("--coop 与 --stagger 不能同时用", flush=True)
        return 2

    def _log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    m = MultiManager(mode=args.mode, log=_log)
    n = m.start(barrier=args.coop, stagger=args.stagger)
    if not n:
        return 1
    if n < 2:
        print("只有 %d 个独立账号，无法互配；退出" % n, flush=True)
        m.stop()
        return 3
    inner_seen = 0
    try:
        end = time.time() + args.seconds
        while time.time() < end:
            time.sleep(10)
            st = m.stats()
            lines = []
            for x in st:
                tag = ("★内配%d" % x["inner"]) if x.get("inner") else ""
                lines.append("#%d %s %d胜%d负 %s"
                             % (x["account"], x.get("state", ""),
                                x["wins"], x["losses"], tag))
            print("[%s] %s" % (time.strftime("%H:%M:%S"), " | ".join(lines)), flush=True)
            if any(x.get("inner") for x in st):
                inner_seen += 1
    finally:
        m.stop()
        print("\n===== 互配实验汇总 =====", flush=True)
        for x in m.stats():
            print("账号#%d  %d胜%d负  当前内配=%s"
                  % (x["account"], x["wins"], x["losses"], x.get("inner")), flush=True)
        print("内配样本轮数：%d" % inner_seen, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
