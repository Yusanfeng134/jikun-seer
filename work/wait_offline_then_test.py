# -*- coding: utf-8 -*-
"""等雷小伊/官方客户端完全退出（无 12xx/18xx Established 连接）后，立刻用协议客户端测 3v3。

最多等 5 分钟；超时也照测（记录当时连接情况）。
"""
import os
import subprocess
import time

PY = r"C:\py312\python.exe"
BOT = r"E:\seer研究室\work\flash_bot.py"
LOG = r"E:\seer研究室\work\wait_offline_log.txt"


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
            conns.append(parts[2].rsplit(":", 1)[0] + ":" + str(rport))
    return conns


def main():
    deadline = time.time() + 300
    while time.time() < deadline:
        conns = game_connections()
        if not conns:
            log("检测到账号已离线（无游戏连接），开始测试")
            break
        log("仍有游戏连接: %s，等待中..." % ", ".join(conns[:4]))
        time.sleep(8)
    else:
        log("等待超时（5 分钟），仍照测")

    env = dict(os.environ)
    env.pop("FLASH_DRY", None)
    env.pop("FLASH_CHECK_UNBAN", None)
    env.pop("FLASH_MATCH_PROBE", None)
    env.update({
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "1",
        "FLASH_SERVER": "101.35.207.167:1278",
        "PEAK_MAX_PER_HOUR": "6",
        "PEAK_MIN_GAP": "30",
        "MATCH_TOTAL_SEC": "150",
        "RESTART_TRIES": "1",
        "HUMAN_PACE_MIN": "5",
        "HUMAN_PACE_MAX": "20",
    })
    out = r"E:\seer研究室\work\test_offline_3v3.txt"
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", BOT, "919067599", "1", "1", "240"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    log("测试结束 exit=%d（日志 %s）" % (rc, out))


if __name__ == "__main__":
    main()
