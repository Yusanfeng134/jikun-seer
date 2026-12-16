"""逐类发送探测：确认哪种 C2S 包会导致服务端断开。"""

from __future__ import annotations

import binascii
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import SeerClient, load_cfg


def read_for(c, secs):
    t = time.time()
    got = []
    while time.time() - t < secs:
        try:
            items = c.poll(0.25)
        except Exception as e:                           # noqa: BLE001
            return got, "断开: %s" % e
        for cmd, body, chk in items:
            got.append(cmd)
    return got, None


def run_case(name, action, wait=8):
    c = SeerClient(load_cfg(), log=lambda m: None)
    ok, err = c.login()
    if not ok:
        print("[%s] 登录失败: %s" % (name, err))
        return
    got, err2 = read_for(c, 2)
    if err2:
        print("[%s] 登录后即断: %s" % (name, err2))
        return
    try:
        action(c)
    except Exception as e:                               # noqa: BLE001
        print("[%s] 发送异常: %s" % (name, e))
        c.close()
        return
    got2, err3 = read_for(c, wait)
    print("[%s] 发送后%s（收到 %d 帧）"
          % (name, err3 if err3 else "存活 %.0fs" % wait, len(got2)))
    c.close()


def main():
    cases = sys.argv[1:] or ["heartbeat", "time", "join"]

    if "heartbeat" in cases:
        run_case("1002 心跳", lambda c: c.send(1002))
    time.sleep(2)
    if "time" in cases:
        run_case("41228 时间", lambda c: c.send(41228, int(time.time()).to_bytes(4, "big")))
    time.sleep(2)
    if "join" in cases:
        def act(c):
            c.send(45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
        run_case("45137 进巅峰", act, wait=12)


if __name__ == "__main__":
    main()
