# -*- coding: utf-8 -*-
"""测试：给浏览器设置 SDK cookie 后，游戏端 appid 登录页是否可用。"""
import asyncio
import json
import os
import subprocess
import time
import urllib.request

import websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if not os.path.isfile(EDGE):
    EDGE = r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
PROFILE = r"E:\seer研究室\work\edge_test_profile2"
DUID = "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"
URL = ("https://account-co.61.com/v3?duid=" + DUID +
       "&appid=20210906002&uid=119049465&scope=userinfo&state=abc123def456"
       "&source=0&number=0&tad=unknown&bg=1"
       "&redirect_url=https%3A%2F%2Faccount-co.61.com%2Fv3%2Fauthorization%2Fsuccess"
       "&originUrl=https%3A%2F%2Faccount-co.61.com%2Fv3")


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
    page = None
    for t in targets or []:
        if t.get("type") == "page":
            page = t
            break
    if page is None:
        print("no page target")
        proc.kill()
        return
    ws_url = page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    mid = 0

    async def call(ws, method, params=None):
        nonlocal mid
        mid += 1
        await ws.send(json.dumps({"id": mid, "method": method,
                                  "params": params or {}}))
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
        await call(ws, "Network.enable")
        await call(ws, "Runtime.enable")
        # 设置 cookie
        for name, value in (("taomee-sdk-duid", DUID),
                            ("TMACMAIN_V3", "7f4b6493959c35e246786b3a1a0e435c")):
            await call(ws, "Network.setCookie", {"name": name, "value": value,
                                                 "domain": ".61.com", "path": "/"})
        await call(ws, "Page.navigate", {"url": URL})
        await asyncio.sleep(6)
        text = await ev(ws, "document.body ? document.body.innerText.slice(0,600) : 'NONE'")
        print("页面文字:", repr(text)[:700])
        shot = await call(ws, "Page.captureScreenshot", {"format": "png"})
        import base64
        open(r"E:\seer研究室\work\edge_login2.png", "wb").write(
            base64.b64decode(shot.get("data") or ""))
        print("截图已保存")
        # 尝试找输入框数量
        cnt = await ev(ws, "document.querySelectorAll('input').length")
        print("input 数量:", cnt)
    proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
