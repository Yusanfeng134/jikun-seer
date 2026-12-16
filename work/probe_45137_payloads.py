# -*- coding: utf-8 -*-
"""穷举 45137 载荷 / 预热组合，寻找能拿到回执的进巅峰方式。

用法: python probe_45137_payloads.py <uid> [3v3|6v6]
"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
mode_name = sys.argv[2] if len(sys.argv) > 2 else "3v3"

if mode_name == "6v6":
    MODE, FIELD = 2, 11
else:
    MODE, FIELD = 1, 1

CANDIDATES = [
    ("baseline preheat+[1,f]", bytes([1, FIELD]), True),
    ("no-preheat [1,f]", bytes([1, FIELD]), False),
    ("empty", b"", True),
    ("[0]", bytes([0]), True),
    ("[1]", bytes([1]), True),
    ("[2]", bytes([2]), True),
    ("[1,0]", bytes([1, 0]), True),
    ("[1,2]", bytes([1, 2]), True),
    ("[2,1]", bytes([2, 1]), True),
    ("[3,1]", bytes([3, 1]), True),
    ("[1,1,0]", bytes([1, 1, 0]), True),
    ("[1,f,0]", bytes([1, FIELD, 0]), True),
    ("[f,1]", bytes([FIELD, 1]), True),
    ("[1,0,0,0,1]", bytes([1, 0, 0, 0, 1]), True),
]

ok, msg = TI.import_token(str(uid))
print("token:", ok, str(msg)[:80])

for name, body, preheat in CANDIDATES:
    bot = None
    try:
        bot = FB.FlashBot(uid, MODE, FIELD)
        bot.connect()
        if preheat:
            bot.peak_preheat()
            time.sleep(0.3)
        bot.send(45137, body)
        ack = None
        others = []
        closed = False
        t0 = time.time()
        while time.time() - t0 < 4.0:
            frames, closed = bot.read_frames(0.4)
            for c, b in frames:
                if c == 45137:
                    ack = b.hex()
                else:
                    others.append((c, len(b)))
            if ack or closed:
                break
        print("%-24s body=%-12s ack=%-10s others=%s closed=%s"
              % (name, body.hex() or "-", ack or "-", others[:4], closed))
        if ack:
            print(">>> 命中！%s 45137 body=%s ack=%s" % (name, body.hex(), ack))
            try:
                bot.send(45139, bytes([MODE, 0]))
                time.sleep(1.5)
                f2, c2 = bot.read_frames(2.5)
                print("    45139 后回包: %s" % [(c, len(b)) for c, b in f2][:6])
            except Exception:  # noqa: BLE001
                pass
            break
    except Exception as e:  # noqa: BLE001
        print("%-24s 异常: %r" % (name, str(e)[:90]))
    finally:
        if bot is not None:
            try:
                bot.close()
            except Exception:  # noqa: BLE001
                pass
        time.sleep(0.8)
print("done")
