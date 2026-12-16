# -*- coding: utf-8 -*-
"""单号跑指定账号：验证"干净新号"的匹配速度。

用法：
    python run_one.py --slot seer_auth_2 --mode 1 --seconds 900
"""
import argparse
import os
import sys
import time

COLLECT = r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect"
sys.path.insert(0, COLLECT)
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", required=True, help="seer_auth_2 / seer_auth 等")
    ap.add_argument("--mode", type=int, default=1, choices=(1, 2))
    ap.add_argument("--seconds", type=float, default=900)
    a = ap.parse_args()

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    import secure_store
    cap = os.path.join(os.path.dirname(os.path.dirname(COLLECT)), "capture")
    prefix = os.path.join(cap, a.slot)
    cfg = secure_store.load(path=prefix) or {}
    if not (cfg.get("refresh_token") and cfg.get("uid")):
        log("读取凭据失败: %s" % prefix)
        return 1
    cfg["_file"] = prefix + ".enc"
    log("使用账号 uid=%s 文件=%s 模式=%s"
        % (cfg.get("uid"), a.slot, "3v3" if a.mode == 1 else "6v6"))

    from peak_runner import PeakRunner
    r = PeakRunner(log=log, mode=a.mode, cfg=cfg)
    if not r.start():
        log("启动被拒绝（该账号已有进程在跑？）state=%s" % r.state)
        return 3
    log("已启动")
    try:
        t0 = time.time()
        while time.time() - t0 < a.seconds:
            time.sleep(10)
            w, l, d, rate = r.win_rate()
            log("状态=%s  %d胜%d负  内配=%s"
                % (r.state, w, l, getattr(r, "_inner", False)))
            if not r.running:
                log("运行已结束")
                break
    finally:
        r.stop()
        w, l, d, rate = r.win_rate()
        log("汇总：%d胜%d负%d平 胜率%.1f%%" % (w, l, d, rate))
    return 0


if __name__ == "__main__":
    sys.exit(main())
