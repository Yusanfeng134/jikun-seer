# -*- coding: utf-8 -*-
"""实时监控：雷小伊点 3V3 时会建立什么连接。

用法：python watch_conn.py --seconds 120
然后在雷小伊里点 3V3，观察输出的连接变化。
"""
import argparse
import subprocess
import time


def conns():
    out = set()
    try:
        r = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                           encoding="gbk", errors="ignore", timeout=10)
        for line in (r.stdout or "").splitlines():
            parts = line.split()
            if len(parts) < 5 or parts[0] != "TCP":
                continue
            local, remote, state, pid = parts[1], parts[2], parts[3], parts[4]
            rip = remote.rsplit(":", 1)[0]
            # 只关注公网连接
            if rip.startswith(("127.", "0.0.0.0", "::")):
                continue
            out.add((local, remote, state, pid))
    except Exception:  # noqa: BLE001
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    a = ap.parse_args()

    def log(m):
        print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    log("开始监控公网连接变化，%s 秒" % a.seconds)
    log(">>> 请现在在雷小伊里点 3V3 <<<")
    prev = conns()
    log("当前 %d 个连接" % len(prev))

    t0 = time.time()
    while time.time() - t0 < a.seconds:
        time.sleep(1.5)
        cur = conns()
        new = cur - prev
        gone = prev - cur
        for c in sorted(new):
            log("+ 新建 %-24s -> %-24s %s pid=%s" % c)
        for c in sorted(gone):
            log("- 断开 %-24s -> %-24s %s" % (c[0], c[1], c[2]))
        prev = cur
    log("监控结束")


if __name__ == "__main__":
    main()
