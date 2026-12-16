# -*- coding: utf-8 -*-
"""依次尝试本机已知 refresh_token，成功后保存到 E:\\seer研究室\\work\\cred_fresh.json。"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap\client")
from try_all_refresh import refresh  # noqa: E402

CANDIDATES = [
    # (uid, refresh_token, appid, duid)
    ("919067599", "7b6ba78b707d4a1191640eb130e3e933", "20210906002", "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"),
    ("919067599", "e7bd079a4d80479e8c60e6070dbf7fdc", "20210906002", ""),
    ("919067599", "81c936236a414487a0724722d603e22c", "20210906002", ""),
    ("919067599", "8715782534b94b13855c0f48683efd4c", "20210906002", "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"),
    ("919067599", "1a81b648c1ce451087a56fd6cd7028bc", "20210906002", "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"),
    ("919067599", "be0110584d8b4cbbacb7ad58f76d1951", "20230714002", "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"),
]

OUT = r"E:\seer研究室\work\cred_fresh.json"
for i, (uid, rt, appid, duid) in enumerate(CANDIDATES):
    print("[%d] uid=%s rt=%s… appid=%s" % (i, uid, rt[:8], appid), end=" ", flush=True)
    res, err = refresh(uid, rt, duid, appid)
    if res:
        print("✅ token=%s… new_rt=%s…" % (res["token"][:10],
                                           (res.get("refresh_token") or "")[:10]))
        json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("saved", OUT)
        sys.exit(0)
    print("❌", err)
    time.sleep(2)
print("all failed")
sys.exit(1)
