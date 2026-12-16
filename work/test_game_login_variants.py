# -*- coding: utf-8 -*-
"""尝试多种参数/请求头组合，让游戏端 appid 登录页可渲染。"""
import asyncio
import json
import os
import subprocess
import time
import urllib.request

import websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROFILE = r"E:\seer研究室\work\edge_test_profile3"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/100.0.4896.127 Safari/537.36")

URLS = [
    ("index", "https://account-co.61.com/v3?duid=%s&appid=20210906002&uid=119049465"
              "&scope=userinfo&state=aaaabbbbcccc&source=0&number=0&tad=unknown&bg=1"
              "&redirect_url=https%%3A%%2F%%2Faccount-co.61.com%%2Fv3%%2Fauthorization%%2Fsuccess"
              "&originUrl=https%%3A%%2F%%2Faccount-co.61.com%%2Fv3" % DUID),
    ("index2", "https://account-co.61.com/v3?appid=20210906002&duid=%s&uid=119049465"
               "&scope=userinfo&state=aaaabbbbcccc&source=0&number=0&tad=unknown&bg=1"
               "&redirect_url=https%%3A%%2F%%2Faccount-co.61.com%%2Fv3%%2Fauthorization%%2Fsuccess"
               "&originUrl=https%%3A%%2F%%2Fseer.61.com" % DUID),
    ("speclogin", "https://account-co.61.com/v3/accountManager/specificLogin?duid=%s"
                  "&appid=20210906002&uid=119049465&scope=&state=aaaabbbbcccc"
                  "&source=0&register=&bg=true&tad=none"
                  "&redirect_url=https%%3A%%2F%%2Fopensdk.61.com%%2Fv1%%2Fauthorization%%2Fsuccess"
                  % DUID),
]


async def main():
    import shutil
    shutil.rmtree(PROFILE, ignore_errors=True)
    os.makedirs(PROFILE, exist_ok=True)
    proc = subprocess.Popen([EDGE, "--remote-debugging-port=9224",
                             "--user-data-dir=" + PROFILE, "--no-first-run",
                             "--no-default-browser-check", "--window-size=1100,800",
                             "about:blank"])
    targets = None
    for _ in range(30):
        try:
            targets = json.loads(urllib.request.urlopen(
                "http://127.0.0.1:9224/json/list", timeout=3).read().decode())
            if targets:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    page = next((t for t in targets or [] if t.get("type") == "page"), None)
    if page is None:
        proc.kill()
        return
    ws_url = page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    mid = 0

    async def call(ws, method, params=None):
        nonlocal mid
        mid += 1
        await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
            if msg.get("id") == mid:
                return msg.get("result") or {}

    async def ev(ws, expr):
        r = await call(ws, "Runtime.evaluate",
                       {"expression": expr, "returnByValue": True})
        return (r.get("result") or {}).get("value")

    async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
        await call(ws, "Page.enable")
        await call(ws, "Runtime.enable")
        await call(ws, "Network.enable")
        await call(ws, "Network.setExtraHTTPHeaders",
                   {"headers": {"Referer": "https://seer.61.com/",
                                "User-Agent": UA,
                                "Origin": "https://seer.61.com"}})
        await call(ws, "Network.setUserAgentOverride", {"userAgent": UA})
        for name, url in URLS:
            await call(ws, "Page.navigate", {"url": url})
            await asyncio.sleep(5)
            try:
                text = await ev(ws, "document.body ? document.body.innerText.slice(0,200) : 'NONE'")
                cnt = await ev(ws, "document.querySelectorAll('input').length")
                print("%-10s input=%s text=%r" % (name, cnt, (text or "")[:120]))
            except Exception as e:  # noqa: BLE001
                print(name, "eval err", repr(e)[:80])
    proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
