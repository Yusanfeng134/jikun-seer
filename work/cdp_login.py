# -*- coding: utf-8 -*-
"""不依赖 Playwright/Node：直接启动 Chrome + CDP(WebSocket) 自动完成账号密码登录，
捕获回调 code 后用 /v3/token/trans 换 token。

用法：
  python cdp_login.py <uid> <password> [appid]
成功后保存 cred_<uid>_fresh.json
"""
import asyncio
import json
import os
import random
import string
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import websockets

BASE = "https://account-co.61.com/v3"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
REDIRECT = "https://opensdk.61.com/v1/authorization/success"
WORK = r"E:\seer研究室\work"
PROFILE = os.path.join(WORK, "chrome_cdp_profile")
PORT = 9223
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def log(m):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)


def state_rand(n=32):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def build_url(appid, uid, state):
    params = {
        "duid": DUID, "appid": appid, "uid": uid, "scope": "", "state": state,
        "source": "0", "register": "", "bg": "true",
        "redirect_url": REDIRECT, "tad": "none",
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


def http_json(url):
    req = urllib.request.Request(url, headers={"Host": "localhost"})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.mid = 0
        self.pending = {}

    async def call(self, method, params=None, timeout=20):
        self.mid += 1
        mid = self.mid
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=end - time.time()))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result") or {}
        raise TimeoutError(method)

    async def recv_until(self, pred, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            try:
                msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=end - time.time()))
            except asyncio.TimeoutError:
                return None
            if pred(msg):
                return msg
        return None

    async def eval(self, expr, timeout=20):
        res = await self.call("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
        }, timeout=timeout)
        return (res.get("result") or {}).get("value")


FILL_JS = r"""
(function(uid, pwd){
  function setVal(el, v){
    const d = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
    d.set.call(el, v);
    el.dispatchEvent(new Event('input', {bubbles:true}));
    el.dispatchEvent(new Event('change', {bubbles:true}));
  }
  const inputs = Array.from(document.querySelectorAll('input'));
  const pwdEl = inputs.find(i => (i.type||'').toLowerCase() === 'password');
  if (!pwdEl) return 'no-password-input';
  const textEls = inputs.filter(i => ['text','tel','number',''].includes((i.type||'text').toLowerCase()));
  const accEl = textEls[0];
  if (accEl) { accEl.focus(); setVal(accEl, uid); }
  pwdEl.focus(); setVal(pwdEl, pwd);
  // 勾选协议
  document.querySelectorAll('input[type=checkbox]').forEach(cb=>{ if(!cb.checked){ try{cb.click();}catch(e){} } });
  // 点登录按钮
  const cands = Array.from(document.querySelectorAll('button,a,div,span'));
  const btn = cands.find(el => /登录|立即登录|登 录/.test((el.innerText||'').trim()) && el.offsetParent !== null);
  if (btn) { btn.click(); return 'clicked:' + (btn.innerText||'').trim().slice(0,20); }
  pwdEl.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', keyCode:13, bubbles:true}));
  return 'enter';
})(%s, %s)
"""


async def main():
    uid = sys.argv[1]
    pwd = sys.argv[2]
    game_appid = sys.argv[3] if len(sys.argv) > 3 else "20210906002"
    # 登录页只接受 Web 端 appid（实测 20210906002 会 422/404）
    appid = "20260522029" if game_appid not in ("20260522029",) else game_appid
    url = build_url(appid, uid, state_rand())
    log("登录页: %s" % url)
    os.makedirs(PROFILE, exist_ok=True)
    log("启动 Chrome(CDP %d)..." % PORT)
    env = os.environ.copy()
    proc = subprocess.Popen([CHROME, "--remote-debugging-port=%d" % PORT,
                             "--user-data-dir=%s" % PROFILE,
                             "--no-first-run", "--no-default-browser-check",
                             "--disable-blink-features=AutomationControlled",
                             "--window-size=1280,900", url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=env)
    targets = None
    for _ in range(40):
        try:
            targets = http_json("http://127.0.0.1:%d/json/list" % PORT)
            if targets:
                break
        except Exception:
            pass
        time.sleep(0.7)
    if not targets:
        log("CDP 端口未就绪")
        proc.kill()
        return 1
    page = None
    for t in targets:
        if t.get("type") == "page":
            page = t
            break
    if not page:
        log("没有 page target")
        proc.kill()
        return 1
    log("目标页面: %s" % page.get("url", "")[:100])
    _ws_url = page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    _ws = None
    for _try in range(20):
        try:
            _ws = await websockets.connect(_ws_url, max_size=64 * 1024 * 1024)
            break
        except Exception as _e:  # noqa: BLE001
            log("CDP 连接重试 %d/20: %r" % (_try + 1, str(_e)[:60]))
            await asyncio.sleep(1.0)
    if _ws is None:
        log("CDP WebSocket 连接失败")
        proc.kill()
        return 1
    async with _ws as ws:
        cdp = CDP(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call("Page.navigate", {"url": url})
        await asyncio.sleep(6)
        shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
        import base64
        open(os.path.join(WORK, "cdp_s1.png"), "wb").write(base64.b64decode(shot["data"]))
        log("已截图 cdp_s1.png")
        # 尝试所有 frame 填写（同源 iframe 可直接在主页 JS 里找）
        captured = {}

        async def read_href():
            try:
                return await cdp.eval("location.href")
            except Exception:
                return ""

        deadline = time.time() + 150
        clicked = False
        while time.time() < deadline:
            href = await read_href()
            if href and "code=" in href and "uid=" in href:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                captured["code"] = (q.get("code") or [None])[0]
                captured["uid"] = (q.get("uid") or [None])[0]
                break
            if not clicked:
                try:
                    r = await cdp.eval(FILL_JS % (json.dumps(uid), json.dumps(pwd)))
                    log("填表结果: %s" % r)
                    if r and (str(r).startswith("clicked") or r == "enter"):
                        clicked = True
                except Exception as e:
                    log("填表异常: %r" % e)
            await asyncio.sleep(2)
        try:
            shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
            import base64
            open(os.path.join(WORK, "cdp_s2.png"), "wb").write(base64.b64decode(shot["data"]))
            log("已截图 cdp_s2.png")
        except Exception:
            pass
        proc.kill()
    if "code" not in captured:
        log("❌ 未捕获 code（可能需要验证码/短信，或表单结构不同）")
        return 1
    log("✅ code=%s uid=%s" % (captured["code"][:8] + "…", captured["uid"]))
    # 兑换游戏端 appid 的 token（网页端 appid 换来的 token 无法用于游戏网关）
    res = exchange_code(game_appid, captured["code"])
    log("token/trans: %s" % json.dumps(res, ensure_ascii=False)[:400])
    if isinstance(res, dict) and res.get("result") in (0, "0"):
        data = res.get("data") or {}
        out = {"uid": data.get("uid") or captured.get("uid"),
               "token": data.get("token"),
               "refresh_token": data.get("refresh_token"),
               "expire": data.get("expire"),
               "login_type": data.get("login_type"),
               "appid": appid, "duid": DUID,
               "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        path = os.path.join(WORK, "cred_%s_fresh.json" % uid)
        json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log("✅ 已保存: %s" % path)
        return 0
    log("❌ token 兑换失败")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
