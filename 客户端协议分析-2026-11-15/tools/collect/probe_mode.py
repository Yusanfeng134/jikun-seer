"""探测 45137 的模式参数：不同 body 试一遍，看哪种会触发匹配通知(45141)。

用法: python probe_mode.py
"""

from __future__ import annotations

import binascii
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import SeerClient, load_cfg

C_JOIN, S_JOIN, S_MATCH, S_BP, S_READY = 45137, 45141, 45144, 2404, 2404


def probe(mode_values):
    cfg = load_cfg()
    c = SeerClient(cfg, log=lambda m: print(m, flush=True))
    ok, err = c.login()
    if not ok:
        print("登录失败:", err)
        return
    # 等数据推完
    print("等待登录数据推完…")
    last = time.time()
    start = time.time()
    while time.time() - start < 20:
        try:
            items = c.poll(0.2)
        except Exception:                                # noqa: BLE001
            break
        if items:
            last = time.time()
        if time.time() - last > 1.5:
            break

    for mode in mode_values:
        body = int(mode).to_bytes(4, "big") + (2).to_bytes(4, "big")
        print("\n=== 试 mode=%d body=%s ===" % (mode, binascii.hexlify(body).decode()))
        try:
            c.send(C_JOIN, body)
        except Exception as e:                           # noqa: BLE001
            print("发送失败:", e)
            return
        t = time.time()
        got = []
        while time.time() - t < 15:
            try:
                items = c.poll(0.25)
            except Exception as e:                       # noqa: BLE001
                print("连接断开:", e)
                return
            for cmd, data, chk in items:
                if cmd in (45137, 45141, 45144, 2404, 47341, 2504):
                    got.append(cmd)
                    print("  S2C cmd=%-6d len=%d body=%s"
                          % (cmd, len(data) + 17, binascii.hexlify(data[:32]).decode()))
            if 45141 in got:
                print("  !! 匹配成功！mode=%d" % mode)
                break
        if 45141 in got:
            break
    c.close()


if __name__ == "__main__":
    vals = [int(x) for x in sys.argv[1:]] or [2, 3, 4, 1]
    probe(vals)
