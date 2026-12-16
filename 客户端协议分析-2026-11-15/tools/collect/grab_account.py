"""抓取新账号凭据：MITM + 系统代理，用户登录后自动保存为 seer_auth_N.enc。

用法：
    python grab_account.py --slot 2            # 抓第 2 个号
    python grab_account.py --slot 2 --timeout 300
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import socket
import subprocess
import sys
import time
import winreg

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

import paths                     # noqa: E402
import secure_store              # noqa: E402

BODY_DIR = r"C:\pktcap\mitm\bodies"
MITM = os.path.join(_HERE, "mitm_proxy.ps1")
LAUNCHER = r"D:\SeerLauncher\SeerLauncher.exe"


def set_proxy(enable: bool, port=8899):
    k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                       r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
                       0, winreg.KEY_SET_VALUE)
    winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 1 if enable else 0)
    if enable:
        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, "127.0.0.1:%d" % port)
    winreg.CloseKey(k)


def mitm_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8899), timeout=1):
            return True
    except OSError:
        pass
    try:
        subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                          "-File", MITM, "-Port", "8899"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:                                # noqa: BLE001
        return False
    for _ in range(30):
        try:
            with socket.create_connection(("127.0.0.1", 8899), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def newest_token(since: float):
    best = None
    for f in glob.glob(os.path.join(BODY_DIR, "*")):
        try:
            if os.path.getmtime(f) < since:
                continue
            data = open(f, "rb").read()
        except OSError:
            continue
        if b"refresh_token" not in data:
            continue
        for m in re.finditer(rb"\{[^\r\n]*refresh_token[^\r\n]*\}", data):
            try:
                obj = json.loads(m.group(0).decode("utf-8", "ignore"))
                d = obj.get("data") or {}
                if d.get("refresh_token"):
                    mt = os.path.getmtime(f)
                    if best is None or mt > best[0]:
                        best = (mt, d)
            except Exception:                        # noqa: BLE001
                pass
    return best[1] if best else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", type=int, required=True, help="账号序号（2、3…）")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--no-launch", action="store_true",
                    help="不自动启动登录器（由用户自己打开）")
    a = ap.parse_args(argv)

    if not mitm_up():
        print("MITM 启动失败")
        return 1
    # 清理旧 account 抓包
    for f in glob.glob(os.path.join(BODY_DIR, "*account-co*")):
        try:
            os.remove(f)
        except OSError:
            pass
    set_proxy(True)
    since = time.time()
    print("=" * 60)
    print("请现在用【第 %d 个账号】登录：" % a.slot)
    print("  1. 打开登录器（已为你启动）")
    print("  2. 输入该账号的米米号和密码登录")
    print("  3. 登录成功后（停在登录器首页即可，不要点开始游戏）")
    print("等待抓取…（超时 %d 秒）" % a.timeout)
    print("=" * 60)
    if not a.no_launch:
        try:
            subprocess.Popen([LAUNCHER])
        except Exception as e:                       # noqa: BLE001
            print("启动登录器失败（请手动打开）: %s" % e)

    d = None
    end = time.time() + a.timeout
    while time.time() < end:
        d = newest_token(since)
        if d:
            break
        time.sleep(1)

    set_proxy(False)
    if not d:
        print("❌ 未抓到凭据（超时）。请确认登录时系统代理生效、且登录成功。")
        return 1

    uid = str(d.get("uid"))
    path = os.path.join(paths.CAPTURE, "seer_auth_%d" % a.slot)
    cfg = {"uid": uid, "duid": "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
           "appid": "20210906002", "refresh_token": d.get("refresh_token"),
           "updated": time.strftime("%Y-%m-%dT%H:%M")}
    ok = secure_store.save(cfg, path=path)
    print("✅ 账号 %d 已保存：uid=%s 文件=%s.enc" % (a.slot, uid, path))
    print("（代理已关闭）")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
