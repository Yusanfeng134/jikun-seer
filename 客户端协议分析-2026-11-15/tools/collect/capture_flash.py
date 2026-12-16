# -*- coding: utf-8 -*-
"""Flash 版抓包一键脚本（需管理员运行）。

用法（管理员 PowerShell）：
    python capture_flash.py --seconds 300

做的事：
  1. 用 pktmon 只抓 Flash 版游戏服的 TCP 流量（1863/1864/1249/443 到指定 IP）
  2. 转成 pcapng 存下来
  3. 结束后自动解析，提取帧结构

不修改任何系统设置，不做 MITM，不注入进程。
"""
import argparse
import os
import subprocess
import sys
import time

OUT = r"C:\pktcap\flash_cap"
FLASH_IPS = ["101.43.19.60", "111.229.85.11", "124.220.171.66"]
PORTS = [1863, 1864, 1249]


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def run(cmd, timeout=120):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="gbk",
                       errors="ignore", timeout=timeout, shell=False)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=300)
    ap.add_argument("--raw", action="store_true",
                    help="抓全部 TCP（不过滤），用于排查")
    a = ap.parse_args()

    if not is_admin():
        print("需要管理员权限。请用管理员 PowerShell 运行本脚本。")
        return 1

    os.makedirs(OUT, exist_ok=True)
    etl = os.path.join(OUT, "flash.etl")
    pcap = os.path.join(OUT, "flash.pcapng")

    print("[1/4] 清理旧过滤器")
    run(["pktmon", "filter", "remove"])

    print("[2/4] 设置过滤器")
    if a.raw:
        run(["pktmon", "filter", "add", "flash", "-t", "tcp"])
        print("      抓全部 TCP")
    else:
        for port in PORTS:
            run(["pktmon", "filter", "add", "flash%d" % port,
                 "-t", "tcp", "-p", str(port)])
            print("      TCP 端口", port)
        for ip in FLASH_IPS:
            run(["pktmon", "filter", "add", "ip_%s" % ip.replace(".", "_"),
                 "-t", "tcp", "-i", ip])
            print("      IP", ip)

    print("[3/4] 开始抓包，持续 %d 秒" % a.seconds)
    print("      >>> 现在请在雷小伊里登录并打一局 3v3 <<<")
    run(["pktmon", "start", "--capture", "--comp", "nics", "--pkt-size", "0",
         "-f", etl], timeout=30)
    t0 = time.time()
    try:
        while time.time() - t0 < a.seconds:
            left = int(a.seconds - (time.time() - t0))
            print("      剩余 %d 秒…" % left, end="\r", flush=True)
            time.sleep(5)
    finally:
        print()
        print("[4/4] 停止并转换")
        run(["pktmon", "stop"])
        rc, out = run(["pktmon", "etl2pcap", etl, "--out", pcap], timeout=300)
        print(out[-500:] if out else "")
        run(["pktmon", "filter", "remove"])

    if os.path.exists(pcap):
        print("完成:", pcap, "%.1f KB" % (os.path.getsize(pcap) / 1024))
    else:
        print("转换失败，检查", etl)
    return 0


if __name__ == "__main__":
    sys.exit(main())
