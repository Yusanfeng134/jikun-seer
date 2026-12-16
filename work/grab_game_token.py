# -*- coding: utf-8 -*-
"""走官方启动器登录页（appid=20210906002）：Chrome 打开登录页，用户手动登录，
脚本轮询 CDP /json/list 抓 code → /v3/token/trans 换游戏 token → 保存 cred。

用法：python grab_game_token.py <uid>
"""
import json
import os
import random
import string
import subprocess
import sys
import time
import urllib.parse
import urllib.request

WORK = r"E:\seer研究室\work"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
APPID = "20210906002"
BASE = "https://account-co.61.com/v3"
PORT = 9223
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(WORK, "chrome_game_profile")


def log(m):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)


def state_rand(n=32):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def index_url(uid):
    params = {
        "duid": DUID, "appid": APPID, "uid": uid, "scope": "userinfo",
        "state": state_rand(), "source": "0", "number": "0", "tad": "unknown",
        "bg": "1",
        "redirect_url": "https://account-co.61.com/v3/authorization/success",
        "originUrl": "https://account-co.61.com/v3",
    }
    return BASE + "?" + urllib.parse.urlencode(params)


def http_json(url):
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def exchange_code(code):
    body = urllib.parse.urlencode({"appid": APPID, "duid": DUID, "code": code}).encode()
    req = urllib.request.Request(BASE + "/token/trans", data=body, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Origin": "https://opensdk.61.com", "Referer": "https://opensdk.61.com/",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def main():
    uid = sys.argv[1] if len(sys.argv) > 1 else "119049465"
    url = index_url(uid)
    log("登录页: %s" % url)
    if os.path.isdir(PROFILE):
        import shutil
        shutil.rmtree(PROFILE, ignore_errors=True)
    os.makedirs(PROFILE, exist_ok=True)
    proc = subprocess.Popen([CHROME, "--remote-debugging-port=%d" % PORT,
                             "--user-data-dir=%s" % PROFILE,
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1280,900", url])
    log("Chrome 已启动（请在弹出的窗口里手动输入账号密码登录）")
    code = None
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            targets = http_json("http://127.0.0.1:%d/json/list" % PORT)
        except Exception:
            time.sleep(2)
            continue
        for t in targets:
            u = t.get("url") or ""
            if "code=" in u:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
                code = (q.get("code") or [None])[0]
                log("捕获 code: %s…" % (code or "")[:12])
                break
        if code:
            break
        time.sleep(2)
    if not code:
        log("❌ 未捕获 code（超时）")
        proc.kill()
        return 1
    res = exchange_code(code)
    log("token/trans: %s" % json.dumps(res, ensure_ascii=False)[:300])
    if not (isinstance(res, dict) and res.get("result") in (0, "0")):
        log("❌ 兑换失败")
        proc.kill()
        return 2
    d = res.get("data") or {}
    out = {"uid": d.get("uid") or uid, "token": d.get("token"),
           "refresh_token": d.get("refresh_token"), "expire": d.get("expire"),
           "login_type": d.get("login_type"), "appid": APPID, "duid": DUID,
           "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    path = os.path.join(WORK, "cred_%s_fresh.json" % out["uid"])
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log("✅ 已保存 %s（token=%s… rt=%s…）"
        % (path, (out["token"] or "")[:12], (out["refresh_token"] or "")[:12]))
    proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
