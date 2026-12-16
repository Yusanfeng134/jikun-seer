"""一键编排：等新 token → 发现游戏服地址 → 杀客户端 → 自建登录 → 自动巅峰。

用法（后台跑）：
    python run_auto_peak.py --wait-token 600 --seconds 900
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

BODY_DIR = r"C:\pktcap\mitm\bodies"
LOG = r"C:\pktcap\run_auto_peak.log"
CANDIDATES = [
    ("111.229.168.25", 1212),
    ("101.43.76.68", 1221),
    ("101.34.70.151", 1222),
    ("49.235.76.189", 1212),
    ("106.54.168.193", 1212),
]


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def newest_token():
    best = None
    for f in glob.glob(os.path.join(BODY_DIR, "*account-co*RESP.bin")):
        try:
            data = open(f, "rb").read()
        except OSError:
            continue
        i = data.find(b"{")
        if i < 0:
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(data[i:].decode("utf-8", "ignore"))
        except Exception:                                # noqa: BLE001
            continue
        tok = (obj.get("data") or {}).get("token") if isinstance(obj, dict) else None
        if tok and re.fullmatch(r"[0-9a-f]{32}", tok):
            mt = os.path.getmtime(f)
            if best is None or mt > best[0]:
                best = (mt, tok, f)
    return best


def discover(timeout=6.0):
    """找 Seer.exe 的 12xx 连接地址。"""
    end = time.time() + timeout
    while time.time() < end:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                             capture_output=True, text=True, timeout=10).stdout
        tl = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Seer.exe",
                             "/FO", "CSV", "/NH"],
                            capture_output=True, text=True, timeout=10).stdout
        pid = None
        for line in tl.splitlines():
            parts = [x.strip('"') for x in line.split('","')]
            if len(parts) >= 2 and parts[0].lower() == "seer.exe":
                pid = parts[1]
                break
        for line in out.splitlines():
            f = line.split()
            if len(f) < 5 or f[3] != "ESTABLISHED":
                continue
            if pid and f[4] != pid:
                continue
            host, _, port_s = f[2].rpartition(":")
            try:
                port = int(port_s)
            except ValueError:
                continue
            if 1200 <= port <= 1300:
                return host, port
        time.sleep(0.4)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait-token", type=float, default=600)
    ap.add_argument("--seconds", type=float, default=900)
    args = ap.parse_args(argv)
    open(LOG, "w", encoding="utf-8").close()
    log("=== 等待登录器产生新 token ===")
    t0 = time.time()
    seen = set()
    token = None
    while time.time() - t0 < args.wait_token:
        hit = newest_token()
        if hit and hit[1] not in seen:
            token = hit[1]
            log("抓到 token=%s" % token)
            break
        time.sleep(0.25)
    if not token:
        log("超时：没抓到 token")
        return 1

    srv = discover(6.0)
    hosts = []
    if srv:
        log("发现客户端要连的游戏服: %s:%d" % srv)
        hosts.append(srv)
    hosts.extend(CANDIDATES)

    # 杀掉客户端（抢在它用掉 token 之前）
    subprocess.run(["taskkill", "/F", "/IM", "Seer.exe"], capture_output=True, timeout=15)
    log("已结束 Seer.exe")
    time.sleep(0.6)

    from auto_peak import AutoPeak
    for host, port in hosts:
        log("尝试 %s:%d" % (host, port))
        try:
            ap_ = AutoPeak(host, port, token, observe=False)
            ap_.run(args.seconds)
            if ap_.logged_in:
                log("!! 完成：已在 %s:%d 上以自建客户端登录并尝试自动巅峰" % (host, port))
                return 0
        except Exception as e:                           # noqa: BLE001
            log("  异常: %s" % e)
    log("所有地址都失败")
    return 2


if __name__ == "__main__":
    sys.exit(main())
