# -*- coding: utf-8 -*-
"""探测 41921/41922（阵容读取/切换）协议。

41921 C2S: [seq u32][0 u32]  -> S2C 41921 大型数据（阵容列表）
41922 C2S: [seq u32][2 u32][lineupId u32] -> S2C 41922 [0 u32][id u32]（切换成功）
"""
import sys
import time

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 567064556

import token_import as TI  # noqa: E402
import flash_bot as FB  # noqa: E402

ok, msg = TI.import_token(str(uid))
print("token:", ok, str(msg)[:60])

bot = FB.FlashBot(uid, 1, 1)
bot.connect()
print("登录 OK pets=%d" % len(bot.pets))
print("我方宠物:", ["%08X:种%d:Lv%d" % (p["catchTime"], int(p.get("id") or 0),
                                          int(p.get("level") or 0))
                    for p in bot.pets])

seq = 0x1000
bot.send(41921, seq.to_bytes(4, "big") + (0).to_bytes(4, "big"))
got = bot.wait_for(lambda c, b: c == 41921, 10.0, "41921")
if got and got[0] == 41921 and got[1]:
    body = got[1]
    print("S2C 41921 len=%d" % len(body))
    vals = [int.from_bytes(body[i:i + 4], "big")
            for i in range(0, len(body) - 3, 4)]
    print("u32[0:80]:", vals[:80])
    # 找连续 catchTime 区域
    cts = {p["catchTime"]: p for p in bot.pets}
    runs = []
    for i in range(len(vals)):
        if vals[i] in cts:
            runs.append(i)
    print("命中我方 catchTime 的 u32 索引:", runs[:40])
    for i in runs[:12]:
        print("  idx=%d ct=%08X 种=%d Lv=%d 附近=%s"
              % (i, vals[i], int(cts[vals[i]].get("id") or 0),
                 int(cts[vals[i]].get("level") or 0),
                 [("%08X" % v) if v > 0x40000000 else str(v)
                  for v in vals[max(0, i - 4):i + 8]]))
else:
    print("未收到 41921 响应")

# 尝试读取当前阵容编号：解析 S2C 41921 头部
if got and got[0] == 41921 and got[1]:
    body = got[1]
    print("header u32[0:40]:", [int.from_bytes(body[i:i + 4], "big")
                                for i in range(0, min(160, len(body) - 3), 4)])

bot.close()
