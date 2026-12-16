# -*- coding: utf-8 -*-
"""探测可用测试账号：token / 登录 / 阵容等级 / 45137。"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

for uid in (567064556, 916411792, 918384667):
    ok, msg = TI.import_token(str(uid))
    if not ok:
        print(uid, "token FAIL", str(msg)[:60])
        continue
    try:
        bot = FB.FlashBot(uid, 1, 1)
        bot.connect()
        lv = [int(p.get("level") or 0) for p in bot.pets]
        r = bot.enter_peak_session()
        print("%d 登录OK pets=%d 等级=%s 45137:%s"
              % (uid, len(bot.pets), lv[:8], "OK" if r else "REJECT"))
        if r:
            try:
                bot.safe_abort(queued=False, reason="probe")
            except Exception:  # noqa: BLE001
                pass
        try:
            bot.sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        print(uid, "异常", repr(e)[:100])
    time.sleep(1)
