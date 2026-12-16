"""抢 token 自动化：MITM 一抓到新 token → 立刻结束游戏客户端 → 用我们自己的连接登录。

背景（已实测）：
  - token 一次性：用过的 token 只会收到 17 字节 LOGIN_IN 然后被关
  - 模板登录有效：525 字节登录帧把前 16 字节换成 token 即可
  - 服务端允许"顶号"：我们的连接成功时官方客户端会被踢

流程：
  1. 监听 C:\\pktcap\\mitm\\bodies 下 account-co 的 token 响应
  2. 解析出 token 后立刻 taskkill Seer.exe
  3. 用 token + 模板登录候选游戏服地址

用法：
  python grab_and_login.py --seconds 180 --hosts 111.229.168.25:1212,101.34.70.151:1222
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
LOG = r"C:\pktcap\grab_login.log"


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def find_token():
    """扫 MITM 抓到的 account-co 响应，找最新 token。"""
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
            mtime = os.path.getmtime(f)
            if best is None or mtime > best[0]:
                best = (mtime, tok, f)
    return best


def discover_server(timeout=4.0, ports=(1200, 1300)):
    """从 netstat 找 Seer.exe 的 12xx 连接，返回 (ip, port)。"""
    end = time.time() + timeout
    while time.time() < end:
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                                 capture_output=True, text=True, timeout=10).stdout
        except Exception:                                # noqa: BLE001
            return None
        pid = None
        try:
            import subprocess as sp
            o = sp.run(["tasklist", "/FI", "IMAGENAME eq Seer.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True, timeout=10).stdout
            for line in o.splitlines():
                parts = [x.strip('"') for x in line.split('","')]
                if len(parts) >= 2 and parts[0].lower() == "seer.exe":
                    pid = parts[1]
                    break
        except Exception:                                # noqa: BLE001
            pass
        for line in out.splitlines():
            f = line.split()
            if len(f) < 5 or f[3] != "ESTABLISHED":
                continue
            if pid and f[4] != pid:
                continue
            addr = f[2]
            host, _, port_s = addr.rpartition(":")
            try:
                port = int(port_s)
            except ValueError:
                continue
            if ports[0] <= port <= ports[1]:
                return host, port
        time.sleep(0.4)
    return None


def kill_client():
    subprocess.run(["taskkill", "/F", "/IM", "Seer.exe"],
                   capture_output=True, text=True, timeout=15)


def try_login(token, host, port):
    from self_client import Client
    log("尝试登录 %s:%d (token=%s)" % (host, port, token[:8]))
    try:
        c = Client(host, port, token, dump=r"C:\pktcap\self_frames.tsv")
        c.run(20)
        return c.logged_in
    except Exception as e:                               # noqa: BLE001
        log("登录异常: %s" % e)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=180)
    ap.add_argument("--hosts", default="111.229.168.25:1212,101.34.70.151:1222,"
                                      "49.235.76.189:1212,123.207.190.90:1212")
    ap.add_argument("--skip-kill", action="store_true")
    args = ap.parse_args(argv)

    open(LOG, "w", encoding="utf-8").close()
    log("=== 等待新 token（请在登录器里登录）===")
    t0 = time.time()
    seen = set()
    token = None
    while time.time() - t0 < args.seconds:
        hit = find_token()
        if hit and hit[1] not in seen:
            seen.add(hit[1])
            token = hit[1]
            log("抓到 token=%s (来自 %s)" % (token, os.path.basename(hit[2])))
            break
        time.sleep(0.25)

    if not token:
        log("超时：没抓到新 token")
        return 1

    # 先发现客户端即将连接的游戏服地址（token 出来后客户端会在 1-2 秒内连上）
    discovered = discover_server()
    if discovered:
        log("发现客户端游戏服地址: %s:%d" % discovered)
        args.hosts = "%s:%d,%s" % (discovered[0], discovered[1], args.hosts)

    if not args.skip_kill:
        kill_client()
        log("已结束 Seer.exe（抢在它用 token 之前）")
        time.sleep(0.5)

    for hp in args.hosts.split(","):
        hp = hp.strip()
        if not hp:
            continue
        host, _, port = hp.partition(":")
        if try_login(token, host, int(port)):
            log("!! 成功：已用自建连接登录 %s:%d" % (host, int(port)))
            return 0
        log("  该地址不可用，换下一个")
    log("全部地址都失败")
    return 2


if __name__ == "__main__":
    sys.exit(main())
