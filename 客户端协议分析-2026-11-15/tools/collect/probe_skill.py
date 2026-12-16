"""验证：进巅峰后收到 47341，发 2405 技能，看是否收到 2505 结算。"""

from __future__ import annotations

import binascii
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import SeerClient, load_cfg

SKILLS = [0x8ff9, 0x9288, 0x8ff3, 0x6f19, 0x7c64]


def main():
    c = SeerClient(load_cfg(), log=lambda m: print(m, flush=True))
    ok, err = c.login()
    print("login", ok, err)
    if not ok:
        return
    time.sleep(2)
    # 清空登录数据
    last = time.time()
    while time.time() - last < 2.0:
        try:
            items = c.poll(0.2)
        except Exception:                                # noqa: BLE001
            break
        if items:
            last = time.time()
    c.send(45137, (1).to_bytes(4, "big") + (2).to_bytes(4, "big"))
    print("已发 45137")
    t = time.time()
    sent = 0
    while time.time() - t < 40:
        try:
            items = c.poll(0.25)
        except Exception as e:                           # noqa: BLE001
            print("断开:", e)
            break
        for cmd, body, chk in items:
            if cmd == 45137:
                print("  S2C 45137 len=%d" % (len(body) + 17))
            elif cmd == 47341:
                print("  S2C 47341 出招请求 len=%d" % (len(body) + 17))
                sk = SKILLS[sent % len(SKILLS)]
                try:
                    c.send(2405, int(sk).to_bytes(4, "big"))
                    sent += 1
                    print("    -> C 2405 skill=%#x" % sk)
                except Exception as e:                   # noqa: BLE001
                    print("    发送失败", e)
            elif cmd == 2505:
                print("  S2C 2505 结算 len=%d" % (len(body) + 17))
            elif cmd == 2506:
                print("  S2C 2506 战斗结束")
            elif cmd in (45141, 45144, 2404, 2504):
                print("  S2C %d len=%d body=%s"
                      % (cmd, len(body) + 17, binascii.hexlify(body[:28]).decode()))
    print("共发送技能 %d 次" % sent)
    c.close()


if __name__ == "__main__":
    main()
