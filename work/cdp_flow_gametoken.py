# -*- coding: utf-8 -*-
"""连接已存在的 Chrome CDP(9223)，走官方启动器同款 appid=20210906002 的登录页，
拿到 code 后用 /v3/token/trans 换游戏 token。

用法：python cdp_flow_gametoken.py <uid> <password>
"""
import asyncio
import base64
import json
import os
import random
import string
import sys
import time
import urllib.parse
import urllib.request

import websockets

BASE = "https://account-co.61.com/v3"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
WORK = r"E:\seer研究室\work"
PORT = 9223
APPID = "20210906002"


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
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.mid = 0

    async def call(self, method, params=None, timeout=30):
        self.mid += 1
        mid = self.mid
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=max(0.1, end - time.time())))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result") or {}
        raise TimeoutError(method)

    async def eval(self, expr):
        res = await self.call("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True})
        r = res.get("result") or {}
        if r.get("subtype") == "error":
            raise RuntimeError(r.get("description"))
        return r.get("value")


FILL_JS = r"""
(function(uid, pwd){
  // 优先点“账号密码登录/密码登录”入口
  const all = Array.from(document.querySelectorAll('button,a,div,span,li'));
  const tab = all.find(el => /账号密码登录|密码登录|账号登录/.test((el.innerText||'').trim()) && el.offsetParent !== null);
  const inputs = Array.from(document.querySelectorAll('input'));
  const pwdEl = inputs.find(i => (i.type||'').toLowerCase()==='password');
  if (!pwdEl) {
    if (tab) { tab.click(); return 'tab-clicked'; }
    return 'no-password-input';
  }
  function setVal(el, v){
    const d = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
    d.set.call(el, v);
    el.dispatchEvent(new Event('input', {bubbles:true}));
    el.dispatchEvent(new Event('change', {bubbles:true}));
  }
  const textEls = inputs.filter(i => ['text','tel','number',''].includes((i.type||'text').toLowerCase()));
  const accEl = textEls[0];
  if (accEl) { accEl.focus(); setVal(accEl, uid); }
  pwdEl.focus(); setVal(pwdEl, pwd);
  document.querySelectorAll('input[type=checkbox]').forEach(cb=>{ if(!cb.checked){ try{cb.click();}catch(e){} } });
  const btn = all.find(el => /^(登录|立即登录|登 录)$/.test((el.innerText||'').trim()) && el.offsetParent !== null);
  if (btn) { btn.click(); return 'clicked'; }
  pwdEl.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', keyCode:13, bubbles:true}));
  return 'enter';
})(%s, %s)
"""


async def main():
    uid = sys.argv[1]
    pwd = sys.argv[2]
    targets = http_json("http://127.0.0.1:%d/json/list" % PORT)
    page = None
    for t in targets:
        if t.get("type") == "page":
            page = t
            break
    if page is None:
        raise SystemExit("no page target")
    page["webSocketDebuggerUrl"] = page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    log("attach ws: %s" % page["webSocketDebuggerUrl"][:90])
    ws = None
    last = None
    for _try in range(12):
        try:
            ws = await websockets.connect(page["webSocketDebuggerUrl"], max_size=128 * 1024 * 1024)
            break
        except Exception as _e:
            last = _e
            log("connect 重试 %d: %r" % (_try + 1, _e))
            await asyncio.sleep(1.0)
    if ws is None:
        raise SystemExit("websocket connect failed: %r" % last)
    if True:
        cdp = CDP(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        url = index_url(uid)
        log("navigate: %s" % url)
        await cdp.call("Page.navigate", {"url": url})
        await asyncio.sleep(6)
        shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
        open(os.path.join(WORK, "gt_s1.png"), "wb").write(base64.b64decode(shot["data"]))
        try:
            txt = await cdp.eval("document.body.innerText.slice(0,500)")
            log("页面文本: %r" % (txt or "")[:300])
        except Exception as e:
            log("innerText 失败: %r" % e)
        captured = {}
        clicked = False
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                href = await cdp.eval("location.href")
            except Exception:
                href = ""
            if href and "code=" in href and "uid=" in href:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                captured["code"] = (q.get("code") or [None])[0]
                captured["uid"] = (q.get("uid") or [None])[0]
                log("捕获 code: %s uid=%s" % (str(captured["code"])[:8] + "…", captured["uid"]))
                break
            try:
                r = await cdp.eval(FILL_JS % (json.dumps(uid), json.dumps(pwd)))
                log("填表: %s" % r)
                if r in ("clicked", "enter"):
                    clicked = True
            except Exception as e:
                log("填表异常: %r" % e)
            await asyncio.sleep(2.5)
        try:
            shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
            open(os.path.join(WORK, "gt_s2.png"), "wb").write(base64.b64decode(shot["data"]))
        except Exception:
            pass
    try:
        await ws.close()
    except Exception:
        pass
    if "code" not in captured:
        log("未捕获 code")
        return 1
    body = urllib.parse.urlencode({"appid": APPID, "duid": DUID, "code": captured["code"]}).encode()
    req = urllib.request.Request(BASE + "/token/trans", data=body, headers={
        "User-Agent": "Mozilla/5.0", "Origin": "https://account-co.61.com",
        "Referer": "https://account-co.61.com/",
        "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as r:
        txt = r.read().decode("utf-8", "replace")
    log("token/trans: %s" % txt[:300])
    try:
        j = json.loads(txt)
    except Exception:
        return 2
    if j.get("result") in (0, "0"):
        data = j.get("data") or {}
        out = {"uid": data.get("uid") or uid, "token": data.get("token"),
               "refresh_token": data.get("refresh_token"), "expire": data.get("expire"),
               "login_type": data.get("login_type"), "appid": APPID, "duid": DUID}
        path = os.path.join(WORK, "cred_%s_fresh.json" % uid)
        json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log("✅ 保存 %s" % path)
        return 0
    log("兑换失败")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
