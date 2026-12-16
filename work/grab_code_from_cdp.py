# -*- coding: utf-8 -*-
"""从已打开的 Chrome CDP 标签页里提取 auth code，兑换 token 并保存 cred 文件。"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

WORK = r"E:\seer研究室\work"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
APPID = "20260522029"
UID = "119049465"
PORT = 9223


def http_json(url):
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def exchange_code(code):
    url = "https://account-co.61.com/v3/token/trans"
    body = urllib.parse.urlencode({"appid": APPID, "duid": DUID, "code": code}).encode()
    req = urllib.request.Request(url, data=body, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Origin": "https://opensdk.61.com",
        "Referer": "https://opensdk.61.com/",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        txt = r.read().decode("utf-8", "replace")
    try:
        return json.loads(txt)
    except Exception:  # noqa: BLE001
        return {"raw": txt[:300]}


def main():
    targets = http_json("http://127.0.0.1:%d/json/list" % PORT)
    pages = [t for t in targets if t.get("type") == "page"]
    print("页面数:", len(pages))
    for t in pages:
        u = t.get("url") or ""
        if "opensdk.61.com" not in u or "code=" not in u:
            continue
        q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
        code = (q.get("code") or [None])[0]
        uid = (q.get("uid") or [None])[0]
        print("尝试 code=%s uid=%s" % ((code or "")[:10], uid))
        if not code:
            continue
        res = exchange_code(code)
        print("  token/trans:", json.dumps(res, ensure_ascii=False)[:300])
        if isinstance(res, dict) and res.get("result") in (0, "0"):
            data = res.get("data") or {}
            out = {"uid": data.get("uid") or uid or UID,
                   "token": data.get("token"),
                   "refresh_token": data.get("refresh_token"),
                   "expire": data.get("expire"),
                   "login_type": data.get("login_type"),
                   "appid": APPID, "duid": DUID,
                   "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            path = os.path.join(WORK, "cred_%s_fresh.json" % out["uid"])
            json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print("✅ 已保存:", path, "uid=", out["uid"],
                  "token=", (out["token"] or "")[:12], "rt=", (out["refresh_token"] or "")[:12])
            return 0
    print("没有可用的 code")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
