# -*- coding: utf-8 -*-
"""用 Playwright 自动完成 account-co 账号密码登录，拿 code → 换 token。

用法：
  python login_via_browser.py <uid> <password> [appid]
默认 appid=20210906002（游戏客户端同款）。
成功后在 work/ 下生成 cred_<uid>_fresh.json。
"""
import json
import os
import random
import string
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://account-co.61.com/v3"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
REDIRECT = "https://opensdk.61.com/v1/authorization/success"
WORK = r"E:\seer研究室\work"
SHOTS = os.path.join(WORK, "login_shots")
os.makedirs(SHOTS, exist_ok=True)


def log(m):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)


def state_rand(n=32):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def build_url(appid, uid, state):
    params = {
        "duid": DUID,
        "appid": appid,
        "uid": uid,
        "scope": "",
        "state": state,
        "source": "0",
        "register": "",
        "bg": "true",
        "redirect_url": REDIRECT,
        "tad": "none",
    }
    return BASE + "/accountManager/specificLogin?" + urllib.parse.urlencode(params)


def exchange_code(appid, code):
    url = BASE + "/token/trans"
    body = urllib.parse.urlencode({"appid": appid, "duid": DUID, "code": code}).encode()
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
    except Exception:
        return {"raw": txt[:500]}


def shot(page, name):
    try:
        p = os.path.join(SHOTS, name + ".png")
        page.screenshot(path=p)
        log("  截图: %s" % p)
    except Exception as e:
        log("  截图失败: %r" % e)


def try_fill(frame, uid, pwd):
    """在 frame 内尝试填写账号/密码并点击登录，返回是否点击成功。"""
    filled = False
    try:
        pwd_el = frame.query_selector("input[type=password]")
    except Exception:
        pwd_el = None
    if pwd_el is None:
        return False
    # 账号输入框：passwd 之前最近的 text input
    acc_el = None
    try:
        for el in frame.query_selector_all("input"):
            typ = (el.get_attribute("type") or "text").lower()
            if typ in ("text", "tel", "number", ""):
                acc_el = el
                break
    except Exception:
        acc_el = None
    try:
        if acc_el is not None:
            acc_el.click()
            acc_el.fill("")
            acc_el.type(uid, delay=15)
            filled = True
        pwd_el.click()
        pwd_el.fill("")
        pwd_el.type(pwd, delay=15)
        filled = True
    except Exception as e:
        log("  填表异常: %r" % e)
    if not filled:
        return False
    # 勾选协议（如果有）
    try:
        for cb in frame.query_selector_all("input[type=checkbox]"):
            try:
                if not cb.is_checked():
                    cb.click()
                    time.sleep(0.2)
            except Exception:
                pass
    except Exception:
        pass
    # 点击登录按钮
    for sel in ("button:has-text('登录')", "text=登录", "button:has-text('立即登录')",
                "a:has-text('登录')", ".login-btn", "#loginBtn"):
        try:
            btn = frame.query_selector(sel)
            if btn:
                btn.click()
                log("  已点击登录按钮: %s" % sel)
                return True
        except Exception:
            continue
    # 兜底：回车
    try:
        pwd_el.press("Enter")
        log("  密码框回车提交")
        return True
    except Exception:
        return False


def main():
    uid = sys.argv[1]
    pwd = sys.argv[2]
    appid = sys.argv[3] if len(sys.argv) > 3 else "20210906002"
    from playwright.sync_api import sync_playwright

    state = state_rand()
    url = build_url(appid, uid, state)
    log("打开登录页 appid=%s uid=%s" % (appid, uid))
    captured = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, channel="chrome",
                                    args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
            viewport={"width": 1280, "height": 840})
        page = ctx.new_page()

        def on_nav(frame):
            try:
                u = frame.url
            except Exception:
                return
            if "code=" in u and "uid=" in u:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
                code = (q.get("code") or [None])[0]
                if code and "code" not in captured:
                    captured["code"] = code
                    captured["uid"] = (q.get("uid") or [None])[0]

        page.on("framenavigated", on_nav)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            log("页面加载异常: %r" % e)
        time.sleep(2.5)
        shot(page, "s1_loaded")

        clicked = False
        t0 = time.time()
        while time.time() - t0 < 90:
            if "code" in captured:
                break
            for fr in page.frames:
                try:
                    if try_fill(fr, uid, pwd):
                        clicked = True
                        break
                except Exception as e:
                    continue
            if clicked:
                break
            time.sleep(2)
        shot(page, "s2_after_fill")
        if not clicked:
            log("未找到登录表单（可能页面结构不同），请查看截图")
        # 等待 code（最长 120s）
        t1 = time.time()
        while time.time() - t1 < 120 and "code" not in captured:
            for fr in page.frames:
                try:
                    u = fr.url
                except Exception:
                    continue
                if "code=" in u and "uid=" in u:
                    on_nav(fr)
            time.sleep(1)
        shot(page, "s3_result")
        if "code" not in captured:
            log("未捕获到 code（登录未完成或需要验证码）")
            try:
                browser.close()
            except Exception:
                pass
            return 1
        log("捕获 code=%s uid=%s" % (captured["code"][:8] + "…", captured["uid"]))
        try:
            browser.close()
        except Exception:
            pass

    log("兑换 token...")
    res = exchange_code(appid, captured["code"])
    log("token/trans 响应: %s" % json.dumps(res, ensure_ascii=False)[:400])
    if isinstance(res, dict) and res.get("result") in (0, "0"):
        data = res.get("data") or {}
        out = {
            "uid": data.get("uid") or captured.get("uid"),
            "token": data.get("token"),
            "refresh_token": data.get("refresh_token"),
            "expire": data.get("expire"),
            "login_type": data.get("login_type"),
            "appid": appid,
            "duid": DUID,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        path = os.path.join(WORK, "cred_%s_fresh.json" % uid)
        json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log("✅ token 已保存: %s" % path)
        return 0
    log("❌ token 兑换失败")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
