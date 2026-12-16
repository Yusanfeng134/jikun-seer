# -*- coding: utf-8 -*-
"""等 918 从雷小伊退出（无游戏连接）后，在 101.35.207.167:1272 上测试 3v3。

验证：进巅峰恢复、匹配、BP、开战、换宠修复（v3 逻辑）。
"""
import os
import subprocess
import time

PY = r"C:\py312\python.exe"
BOT = r"E:\seer研究室\work\flash_bot.py"
LOG = r"E:\seer研究室\work\wait_918_offline.log"


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def game_connections():
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                             timeout=15, encoding="utf-8", errors="ignore").stdout
    except Exception:
        return []
    conns = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0] != "TCP" or parts[3] != "ESTABLISHED":
            continue
        try:
            rport = int(parts[2].rsplit(":", 1)[1])
        except (ValueError, IndexError):
            continue
        if 1200 <= rport <= 1900:
            conns.append(parts[2])
    return conns


def main():
    deadline = time.time() + 420
    while time.time() < deadline:
        conns = game_connections()
        if not conns:
            log("检测到 918 已离线，开始测试")
            break
        log("仍有游戏连接: %s，等待退出..." % ", ".join(conns[:3]))
        time.sleep(6)
    else:
        log("等待超时（7 分钟），仍尝试测试")

    env = dict(os.environ)
    for k in ("FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
        env.pop(k, None)
    env.update({
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "1",
        "FLASH_SERVER": "101.35.207.167:1272",
        "PEAK_MAX_PER_HOUR": "6",
        "PEAK_MIN_GAP": "30",
        "MATCH_TOTAL_SEC": "150",
        "RESTART_TRIES": "1",
        "SURRENDER_AFTER_ROUNDS": "30",
        "HUMAN_PACE_MIN": "5",
        "HUMAN_PACE_MAX": "20",
    })
    out = r"E:\seer研究室\work\test_918_1272_3v3.txt"
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", BOT, "918384667", "1", "1", "240"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    log("测试结束 exit=%d（%s）" % (rc, out))


if __name__ == "__main__":
    main()
