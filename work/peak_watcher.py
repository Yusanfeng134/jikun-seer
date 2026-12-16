# -*- coding: utf-8 -*-
"""巅峰开放检测 + 自动验证：每 20 分钟探测一次，开放后立刻跑 10 局 3v3。

- 探测：quick_peak_probe.py <uid> 4（4 个服务器，含新 token）
- 命中（45137 接受）→ 立刻跑 run_6v6_batch.py（10 局，mode=1/field=1）
- 结果写 peak_watch_log.txt
- 时间窗口：08:00 ~ 23:59；连续探测到 24:00 未开放则退出
"""
import os
import subprocess
import time

WORK = r"E:\seer研究室\work"
PY = r"C:\py312\python.exe"
LOG = os.path.join(WORK, "peak_watch_log.txt")
UIDS = [916411792, 918384667]
ROUNDS = 10
INTERVAL = 20 * 60


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def probe(uid, field=1):
    r = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "quick_peak_probe.py"),
                        str(uid), "4", str(field)], capture_output=True, text=True,
                       timeout=200, cwd=WORK, encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    ok = ("\u2705" in out) or ("45137 \u63a5\u53d7" in out)
    log("probe %d: %s" % (uid, "可进巅峰" if ok else "仍不可进"))
    return ok


def run_batch(uid, mode=1, field=1):
    env = dict(os.environ)
    env.update({
        "BATCH_UID": str(uid), "BATCH_MODE": str(mode), "BATCH_FIELD": str(field),
        "BATCH_COUNT": str(ROUNDS), "BATCH_DEBUG": "1",
        "BATCH_PEAK_MAX": "30", "BATCH_DAILY_MAX": "40",
    })
    out = os.path.join(WORK, "peak_watch_batch_%d.txt" % uid)
    log("巅峰已开放！开始跑 %d 局 3v3（uid=%d）→ %s" % (ROUNDS, uid, out))
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", os.path.join(WORK, "run_6v6_batch.py")],
                            stdout=fh, stderr=subprocess.STDOUT, env=env, cwd=WORK).returncode
    log("批次结束 uid=%d exit=%d" % (uid, rc))


def main():
    log("巅峰检测启动：每 %d 分钟探测 %s，开放后跑 %d 局" % (INTERVAL // 60, UIDS, ROUNDS))
    while True:
        now = time.localtime()
        if now.tm_hour >= 23 and now.tm_min > 30:
            log("已过 23:30，停止检测")
            break
        hit = False
        for uid in UIDS:
            try:
                if probe(uid, 1):
                    run_batch(uid, 1, 1)
                    hit = True
                    break
            except Exception as e:  # noqa: BLE001
                log("probe %d 异常: %r" % (uid, str(e)[:80]))
        if hit:
            log("3v3 验证完成")
            break
        # 20:00 之后额外探测 6v6 野区（45137 body field=11）
        if time.localtime().tm_hour >= 20:
            for uid in UIDS:
                try:
                    if probe(uid, 11):
                        run_batch(uid, 2, 11)
                        hit = True
                        break
                except Exception as e:  # noqa: BLE001
                    log("probe6v6 %d 异常: %r" % (uid, str(e)[:80]))
            if hit:
                log("6v6 验证完成")
                break
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
