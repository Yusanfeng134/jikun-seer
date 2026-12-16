# -*- coding: utf-8 -*-
"""通过 CDP 检查启动器页面：登录状态 + 找「开始游戏」按钮。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9229


async def main():
    targets = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d/json/list" % PORT, timeout=5).read().decode())
    page = [t for t in targets if t.get("type") == "page"][0]
    ws_url = page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    mid = 0

    async def call(ws, method, params=None):
        nonlocal mid
        mid += 1
        await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result") or {}

    async def ev(ws, expr):
        r = await call(ws, "Runtime.evaluate",
                       {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    async with websockets.connect(ws_url, max_size=16 * 1024 * 1024) as ws:
        await call(ws, "Runtime.enable")
        print("URL:", await ev(ws, "location.href"))
        print("TEXT:", str(await ev(ws, "document.body.innerText"))[:500])
        print("BUTTONS:", json.dumps(await ev(ws, r"""
(function(){
  var out=[];
  document.querySelectorAll('button,div,a,span').forEach(function(el){
    var t=(el.innerText||'').trim();
    if(!t || t.length>12) return;
    if(/开始|进入|登录|退出|切换|账号/.test(t)) out.push({tag:el.tagName, cls:el.className||'', txt:t});
  });
  return out.slice(0,30);
})()
"""), ensure_ascii=False)[:1200])
        print("INPUTS:", json.dumps(await ev(ws, r"""
(function(){
  var out=[];
  document.querySelectorAll('input').forEach(function(el){out.push({type:el.type,ph:el.placeholder||'',val:(el.value||'').slice(0,20),cls:el.className||''});});
  return out;
})()
"""), ensure_ascii=False)[:800])


if __name__ == "__main__":
    asyncio.run(main())
