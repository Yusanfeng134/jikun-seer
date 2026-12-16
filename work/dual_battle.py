# -*- coding: utf-8 -*-
r"""双账号互配对战：同时用主号+小号登录、进巅峰、匹配，让它们配对并自动打完一局。

前置：
  - E:\seer研究室\work\cred_fresh.json        （主号 919067599，refresh_token）
  - E:\seer研究室\work\cred_small_fresh.json  （小号 916411792，refresh_token；用 get_small_token.py 生成）

用法：
  python dual_battle.py [--mode 1] [--seconds 400]
说明：两账号必须在同一峰值模式、同一时间段入队；双方机器人会自动 BP/加载/出招直到 2506。
"""
import argparse
import io
import json
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import battle_bot as B  # noqa: E402

LOG_DIR = r"E:\seer研究室\work\runtime_logs"
APPID = "20210906002"


def load_cred(path):
    if not os.path.isfile(path):
        return None
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    if not d.get("refresh_token"):
        return None
    return d


def run_side(uid, cred, mode, seconds, tag, result):
    fh = open(os.path.join(LOG_DIR, "dual_%s_%s.log"
                           % (tag, time.strftime("%Y%m%d_%H%M%S"))), "w", encoding="utf-8")
    bot = B.BattleBot(fh, mode=mode, max_seconds=seconds, tag="[%s] " % tag)
    bot.uid = uid
    try:
        for attempt in range(3):
            res, err = B.C.refresh_token(str(uid), cred["refresh_token"],
                                         cred.get("duid", ""), cred.get("appid", APPID))
            if not res:
                bot.log("refresh failed: %s" % err)
                result[tag] = {"error": "refresh: %s" % err}
                return
            try:
                bot.connect(res["token"])
                break
            except Exception as e:
                bot.log("connect failed: %s" % e)
                time.sleep(1)
        else:
            result[tag] = {"error": "connect failed"}
            return
        result[tag] = bot.run()
    except Exception as e:
        try:
            bot.log("fatal: %r" % e)
        except Exception:
            pass
        result[tag] = {"error": repr(e)}
    finally:
        fh.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=400.0)
    ap.add_argument("--delay", type=float, default=2.0, help="第二账号延迟入队秒数")
    args = ap.parse_args()
    os.makedirs(LOG_DIR, exist_ok=True)
    main_cred = load_cred(r"E:\seer研究室\work\cred_fresh.json")
    small_cred = load_cred(r"E:\seer研究室\work\cred_small_fresh.json")
    if not main_cred:
        print("❌ 缺少 cred_fresh.json（主号凭证）")
        return 2
    if not small_cred:
        print("❌ 缺少 cred_small_fresh.json（小号凭证）—— 先运行 get_small_token.py")
        return 2
    print("主号 uid=919067599 / 小号 uid=916411792，mode=%d，开始双账号入队…" % args.mode)
    B.FAST_ENTRY, B.FULL_INIT = False, False
    results = {}
    t1 = threading.Thread(target=run_side, args=(919067599, main_cred, args.mode,
                                                 args.seconds, "main", results))
    t1.start()
    time.sleep(args.delay)
    t2 = threading.Thread(target=run_side, args=(916411792, small_cred, args.mode,
                                                 args.seconds, "small", results))
    t2.start()
    t1.join()
    t2.join()
    print("\n===== 结果 =====")
    print(json.dumps({k: {kk: vv for kk, vv in (v or {}).items()
                          if kk in ("phase", "battle", "turns", "ended", "error", "opp_uid")}
                      for k, v in results.items()}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
