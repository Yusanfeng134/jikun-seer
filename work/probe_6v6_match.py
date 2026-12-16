# -*- coding: utf-8 -*-
"""实验：6v6 匹配 45139 的第二字段应该是 field(11) 还是 mode(2)？

流程：登录 → 进 6v6 巅峰(45137 已证可行) → 依次尝试不同 45139 body，
等待 20 秒看是否出现 45141/45143（匹配成功/BP 开始）；每次失败后重登录避免状态污染。
"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

UID = 567064556
VARIANTS = [
    ("field=11", (1).to_bytes(4, "big") + (11).to_bytes(4, "big") + b"\x00" * 4),
    ("mode=2", (1).to_bytes(4, "big") + (2).to_bytes(4, "big") + b"\x00" * 4),
]

for label, body in VARIANTS:
    TI.import_token(str(UID))
    bot = FB.FlashBot(UID, 2, 11)
    try:
        bot.connect()
        if not bot.enter_peak_session():
            print(label, "→ 45137 进巅峰失败")
            continue
        time.sleep(0.3)
        bot.send(45139, body)
        got_41 = None
        got_43 = False
        rejected = False
        end = time.time() + 20
        while time.time() < end:
            frames, closed = bot.read_frames(1.0)
            for c, b in frames:
                if c == 45141 and len(b) >= 8:
                    got_41 = (FB.B.u32(b, 0), FB.B.u32(b, 4))
                if c == 45143:
                    got_43 = True
                if c == 45139 and len(b) == 0:
                    rejected = True
            if got_41 or got_43 or rejected or closed:
                break
        print(label, "→ 45141:", got_41, "45143:", got_43, "被拒:", rejected)
        try:
            bot.safe_abort(queued=bool(got_41), reason="exp")
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        print(label, "异常:", repr(e)[:120])
    finally:
        try:
            bot.sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
    time.sleep(3)
