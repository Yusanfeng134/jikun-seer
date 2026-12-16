# -*- coding: utf-8 -*-
"""分级试探 real-init：从最小帧量开始，逐级加码。

安全原则（2026-11-19 两次失败教训）：
  1. 每一级都从**全新登录**开始，不在被限的会话上继续发
  2. 任何一级出现 10053/断开 → **立刻停止整个测试**，不加码
  3. 级间留足间隔，避免叠加处罚
  4. 只用本号 catchTime（离线已验证）

用法：
    python probe_init_ladder.py --slot seer_auth_2 --steps 1,2,4,8 --wait 90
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
    ap.add_argument("--slot", default="seer_auth_2")
    ap.add_argument("--mode", type=int, default=1, choices=(1, 2))
    ap.add_argument("--steps", default="1,2,4")
    ap.add_argument("--wait", type=float, default=90,
                    help="每级之间等待秒数")
    ap.add_argument("--observe", type=float, default=45,
                    help="每级发送后观察多少秒判断是否被断开")
    a = ap.parse_args()

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    import secure_store
    import config
    cap = os.path.join(os.path.dirname(os.path.dirname(COLLECT)), "capture")
    prefix = os.path.join(cap, a.slot)

    steps = [int(x) for x in a.steps.split(",") if x.strip()]
    log("分级试探计划: rounds=%s  每级间隔 %ds 观察 %ds"
        % (steps, a.wait, a.observe))

    results = []
    for i, rounds in enumerate(steps, 1):
        cfg = secure_store.load(path=prefix) or {}
        if not (cfg.get("refresh_token") and cfg.get("uid")):
            log("凭据读取失败，终止")
            return 2
        cfg["_file"] = prefix + ".enc"

        config.save({"init_mode": "real", "init_rounds": rounds,
                     "full_init": False})

        log("=" * 60)
        log("第 %d/%d 级：init_rounds=%d" % (i, len(steps), rounds))

        from peak_runner import PeakRunner
        flags = {"disconnected": False, "init_ok": False, "login_ok": False}

        def rlog(m):
            log("   " + m)
            if "连接断开" in m or "10053" in m or "会话异常" in m:
                if "初始化帧" not in m:
                    flags["disconnected"] = True
            if "real-init" in m and "已发" in m:
                flags["init_ok"] = True
            if "登录成功" in m:
                flags["login_ok"] = True

        r = PeakRunner(log=rlog, mode=a.mode, cfg=cfg)
        if not r.start():
            log("启动被拒绝（账号被占用）")
            return 3
        t_end = time.time() + a.observe
        while time.time() < t_end and r.running:
            time.sleep(2)
            if flags["disconnected"]:
                break
        r.stop()

        bad = flags["disconnected"]
        results.append((rounds, not bad, flags["init_ok"], flags["login_ok"]))
        log("第 %d 级结果：%s（init_ok=%s login_ok=%s）"
            % (i, "❌ 被断开" if bad else "✅ 未断开",
               flags["init_ok"], flags["login_ok"]))

        if bad:
            log("检测到断开，停止加码（保护账号）")
            break
        if i < len(steps):
            log("等待 %d 秒后进入下一级…" % a.wait)
            time.sleep(a.wait)

    config.save({"init_mode": "slim"})
    log("已恢复 init_mode=slim")

    log("=" * 60)
    log("汇总：")
    for rounds, ok, iok, lok in results:
        log("  rounds=%-3d %s  init_ok=%-5s login_ok=%s"
            % (rounds, "通过" if ok else "失败", iok, lok))
    passed = [r for r, ok, _i, _l in results if ok]
    log("最大安全级: %s" % (max(passed) if passed else "无（全部被断开）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
