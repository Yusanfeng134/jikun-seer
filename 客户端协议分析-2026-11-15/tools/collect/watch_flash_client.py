# -*- coding: utf-8 -*-
"""监控雷小伊（Flash 版）的匹配行为。

手段：
  1. 网络层：跟踪到 Flash 服务器（101.43.19.60 / 111.229.85.11 / 124.220.171.66）的连接变化
  2. 文件层：监视赛尔号目录下的战报/记录文件新增
不干扰、不注入、不发送任何数据。
"""
import argparse
import glob
import os
import subprocess
import time

FLASH_SERVERS = {"101.43.19.60", "111.229.85.11", "124.220.171.66"}
GAME_DIRS = [
    r"C:\Users\陈富楚\Desktop\赛尔号\seer_cfg",
    r"C:\Users\陈富楚\Desktop\赛尔号\data",
]


def snapshot_files():
    out = {}
    for root in GAME_DIRS:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(dirpath, f)
                try:
                    out[p] = os.path.getmtime(p)
                except OSError:
                    pass
    return out


def netstat_flash():
    """返回当前到 Flash 服务器的连接 [(local, remote, state, pid)]。"""
    rows = []
    try:
        r = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                           encoding="gbk", errors="ignore", timeout=10)
        for line in (r.stdout or "").splitlines():
            parts = line.split()
            if len(parts) < 5 or parts[0] != "TCP":
                continue
            local, remote, state, pid = parts[1], parts[2], parts[3], parts[4]
            ip = remote.rsplit(":", 1)[0]
            if ip in FLASH_SERVERS:
                rows.append((local, remote, state, pid))
    except Exception:  # noqa: BLE001
        pass
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    seen_files = snapshot_files()
    prev_conn = set()
    log("开始监控雷小伊（Flash 版） 时长 %s 分钟" % a.minutes)
    log("跟踪服务器: %s" % ", ".join(sorted(FLASH_SERVERS)))

    t0 = time.time()
    while time.time() - t0 < a.minutes * 60:
        time.sleep(5)
        # 连接变化
        conns = netstat_flash()
        cur = {(c[1], c[2]) for c in conns}
        for local, remote, state, pid in conns:
            if (remote, state) not in prev_conn:
                log("连接 %-22s -> %-22s %s pid=%s"
                    % (local, remote, state, pid))
        prev_conn = cur
        # 文件新增
        files = snapshot_files()
        for p, mt in files.items():
            if p not in seen_files:
                log("新文件: %s" % p.replace(r"C:\Users\陈富楚\Desktop\赛尔号", ""))
        seen_files = files
    log("监控结束")


if __name__ == "__main__":
    main()
