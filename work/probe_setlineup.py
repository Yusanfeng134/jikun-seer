# -*- coding: utf-8 -*-
"""测试 41922（使用阵容）命令能否直接生效。"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 567064556
ids = [int(x) for x in (sys.argv[2:] or ["10", "3", "1"])]

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

ok, msg = TI.import_token(str(uid))
print("token:", ok, str(msg)[:50])

bot = FB.FlashBot(uid, 1, 1)
bot.connect()
print("登录 OK pets=%d" % len(bot.pets))

seq = 0x2000
for lid in ids:
    seq += 1
    try:
        bot.send(41922, seq.to_bytes(4, "big") + (2).to_bytes(4, "big")
                 + lid.to_bytes(4, "big"))
    except Exception as e:  # noqa: BLE001
        print("send 41922 id=%d 异常: %r" % (lid, str(e)[:80]))
        break
    got = bot.wait_for(lambda c, b: c == 41922, 6.0, "41922")
    if got and got[0] == 41922:
        b = got[1] or b""
        vals = [int.from_bytes(b[i:i + 4], "big") for i in range(0, len(b) - 3, 4)]
        print("id=%d -> S2C 41922 len=%d vals=%s" % (lid, len(b), vals))
    else:
        print("id=%d -> 无响应/断线" % lid)
    time.sleep(0.8)

try:
    if getattr(bot, "sess", None) is not None:
        bot.sess.sock.close()
except Exception:  # noqa: BLE001
    pass
print("done")
