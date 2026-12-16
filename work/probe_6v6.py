# -*- coding: utf-8 -*-
"""探测 6v6 巅峰入口（mode=2）。"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

for uid in (567064556, 916411792):
    ok, msg = TI.import_token(str(uid))
    if not ok:
        print(uid, "token FAIL", str(msg)[:60])
        continue
    try:
        bot = FB.FlashBot(uid, 2, 1)     # mode=2 -> 6v6
        bot.connect()
        lv = [int(p.get("level") or 0) for p in bot.pets]
        r = bot.enter_peak_session()
        print("%d 6v6 登录OK pets=%d 45137:%s" % (uid, len(bot.pets), "OK" if r else "REJECT"))
        if r:
            try:
                bot.safe_abort(queued=False, reason="probe6")
            except Exception:  # noqa: BLE001
                pass
        try:
            bot.sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        print(uid, "6v6 异常", repr(e)[:110])
    time.sleep(1)
