# -*- coding: utf-8 -*-
"""主号匹配恢复探测：每 10 分钟轻量尝试一次匹配（只等 30 秒、不取消匹配），
一旦匹配成功立即继续打完一局（验证换宠修复）。

时限：到今晚 23:25（6v6 狂野 23:30 关闭；3v3 23:00 已关）。
"""
import os
import subprocess
import time

LOG = r"E:\seer研究室\work\watch_match_919.log"
PY = r"C:\py312\python.exe"
BOT = r"E:\seer研究室\work\flash_bot.py"
DEADLINE = time.mktime(time.strptime("2026-11-26 23:25:00", "%Y-%m-%d %H:%M:%S"))
INTERVAL = 10 * 60


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_probe(tag):
    env = dict(os.environ)
    env.update({
        "FLASH_MATCH_PROBE": "1",
        "PROBE_MATCH_SEC": "30",
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "1",
        "FLASH_SERVER": "101.35.207.167:1278",
        "PEAK_MAX_PER_HOUR": "20",
        "PEAK_MIN_GAP": "20",
    })
    out = r"E:\seer研究室\work\watch_match_919_%s.txt" % tag
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", BOT, "919067599", "2", "11", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env,
                            timeout=420).returncode
    log("探测 #%s exit=%d（日志 %s）" % (tag, rc, out))
    return rc


def main():
    log("=== 主号匹配恢复探测启动（每 %d 分钟，截止 23:25） ===" % (INTERVAL // 60))
    n = 0
    while time.time() < DEADLINE:
        n += 1
        try:
            rc = run_probe(str(n))
        except subprocess.TimeoutExpired:
            log("探测超时（进程挂起），跳过")
            rc = -1
        if rc == 0:
            log("*** 匹配恢复并完成战斗，探测结束 ***")
            return 0
        if time.time() >= DEADLINE:
            break
        time.sleep(INTERVAL)
    log("=== 探测结束（未恢复或已到时限） ===")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
