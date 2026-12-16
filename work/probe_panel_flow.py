# -*- coding: utf-8 -*-
"""尝试复现“打开精灵面板 → 读阵容(41921) → 切换阵容(41922)”的最小命令序列。"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 567064556

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

ok, msg = TI.import_token(str(uid))
print("token:", ok, str(msg)[:50])

bot = FB.FlashBot(uid, 1, 1)
bot.connect()
print("登录 OK pets=%d" % len(bot.pets))


def step(cmd, body, wait_cmd=None, timeout=6.0, label=""):
    try:
        bot.send(cmd, body)
    except Exception as e:  # noqa: BLE001
        print("send %s(%d) 异常: %r" % (label, cmd, str(e)[:80]))
        return None
    if wait_cmd:
        got = bot.wait_for(lambda c, b: c == wait_cmd, timeout, label)
        if got and got[0] == wait_cmd:
            print("%s(%d) -> S2C %d len=%d"
                  % (label, cmd, wait_cmd, len(got[1] or b"")))
            return got[1]
        print("%s(%d) -> 无响应" % (label, cmd))
    return None


# 1) 尝试面板/功能打开序列（来自抓包 21:32:33 附近）
step(43706, b"", 43706, 5.0, "open?")
step(46046, (4).to_bytes(4, "big") + (0x0B61).to_bytes(4, "big")
     + (0x0B62).to_bytes(4, "big") + (0x31E8).to_bytes(4, "big")
     + (0x31E9).to_bytes(4, "big"), 46046, 5.0, "panel?")
time.sleep(0.5)
body = step(41921, (0).to_bytes(4, "big") + (0).to_bytes(4, "big"), 41921, 6.0, "lineup")
if body:
    vals = [int.from_bytes(body[i:i + 4], "big") for i in range(0, len(body) - 3, 4)]
    print("41921 u32[:80]:", vals[:80])

try:
    if getattr(bot, "sess", None) is not None:
        bot.sess.sock.close()
except Exception:  # noqa: BLE001
    pass
print("done")
