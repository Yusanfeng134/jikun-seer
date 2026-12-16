"""诊断：登录后只读不发送，观察服务端何时断开，并统计收到的命令。"""

from __future__ import annotations

import collections
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import SeerClient, load_cfg


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 40
    c = SeerClient(load_cfg(), log=lambda m: print(m, flush=True))
    t0 = time.time()
    ok, err = c.login()
    print("login:", ok, err, "耗时 %.1fs" % (time.time() - t0))
    if not ok:
        return
    cnt = collections.Counter()
    t1 = time.time()
    closed = None
    while time.time() - t1 < secs:
        try:
            items = c.poll(0.3)
        except Exception as e:                           # noqa: BLE001
            closed = time.time() - t1
            print("断开: %s（登录后 %.1f 秒）" % (e, closed))
            break
        for cmd, body, chk in items:
            cnt[cmd] += 1
    print("存活 %.1f 秒，收到 %d 帧" % (time.time() - t1, sum(cnt.values())))
    print("命令分布(前 15):", cnt.most_common(15))
    c.close()


if __name__ == "__main__":
    main()
