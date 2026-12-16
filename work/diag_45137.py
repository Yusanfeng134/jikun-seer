# -*- coding: utf-8 -*-
"""诊断 45137 进巅峰被拒：打印发送后 8 秒内服务端所有回包，判断是禁赛还是未开放。"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 919067599
mode = int(sys.argv[2]) if len(sys.argv) > 2 else 1
field = int(sys.argv[3]) if len(sys.argv) > 3 else 1

ok, msg = TI.import_token(str(uid))
print("token:", ok, str(msg)[:80])
bot = FB.FlashBot(uid, mode, field)
try:
    bot.connect()
    print("登录成功 pets=%d" % len(bot.pets))
    bot.peak_preheat()
    print("预热完成，发送 45137 [%d][%d]" % (1, field))
    bot.send(45137, bytes([1, field]))
    t0 = time.time()
    while time.time() - t0 < 8:
        frames, closed = bot.read_frames(0.5)
        for c, b in frames:
            print("  S2C cmd=%d len=%d body=%s" % (c, len(b), b.hex()[:120]))
        if closed:
            print("  连接关闭")
            break
finally:
    try:
        bot.safe_abort(queued=False, reason="diag")
    except Exception:  # noqa: BLE001
        pass
    try:
        bot.close()
    except Exception:  # noqa: BLE001
        pass
print("done")
