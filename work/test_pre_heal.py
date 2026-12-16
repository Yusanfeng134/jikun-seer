# -*- coding: utf-8 -*-
"""实测赛前回血（pre_battle_heal）：登录 → 读背包 → 2306 治疗 → 复查。"""
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

from flash_bot import FlashBot  # noqa: E402


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
    bot = FlashBot(uid, 1, 1)
    bot.connect()
    print("login OK pets=%d" % len(bot.pets))
    ok = bot.pre_battle_heal()
    print("pre_battle_heal ->", ok)
    try:
        bot.sess.sock.shutdown(2)
    except OSError:
        pass
    try:
        bot.sess.sock.close()
    except OSError:
        pass
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
