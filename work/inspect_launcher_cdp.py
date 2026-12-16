# -*- coding: utf-8 -*-
"""通过 CDP 检查 SeerLauncher(Electron) 的本地存储，找登录 token。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9229


def http_json(path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (PORT, path), timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


async def inspect_target(t):
    ws_url = t.get("webSocketDebuggerUrl")
    if not ws_url:
        return
    ws_url = ws_url.replace("localhost", "127.0.0.1")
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
                       {"expression": expr, "returnByValue": True})
        return (r.get("result") or {}).get("value")

    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            await call(ws, "Runtime.enable")
            url = await ev(ws, "location.href")
            print("=== target: %s | %s" % (t.get("type"), (url or "")[:120]))
            data = await ev(ws, r"""
(function(){
  function dump(store){
    try {
      var out = {};
      for (var i=0;i<store.length;i++){ var k=store.key(i); var v=store.getItem(k); out[k]= v && v.length>400 ? v.slice(0,400)+'...' : v; }
      return out;
    } catch(e){ return {err:String(e)}; }
  }
  return {local: dump(localStorage), session: dump(sessionStorage), cookie: document.cookie};
})()
""")
            if not isinstance(data, dict):
                return
            for kind in ("local", "session"):
                store = data.get(kind) or {}
                print("  %s keys: %d" % (kind, len(store)))
                for k, v in list(store.items())[:25]:
                    sval = str(v)
                    if len(sval) > 160:
                        sval = sval[:160] + "..."
                    print("    %s = %s" % (k[:40], sval))
            print("  cookie:", str(data.get("cookie"))[:200])
            # 找 refreshToken 相关键
            for kind in ("local", "session"):
                for k, v in (data.get(kind) or {}).items():
                    if "token" in k.lower() or "refresh" in k.lower():
                        print("  ** %s.%s = %s" % (kind, k, str(v)[:200]))
    except Exception as e:  # noqa: BLE001
        print("  target error:", repr(e)[:120])


async def main():
    targets = http_json("/json/list")
    print("targets:", len(targets))
    for t in targets:
        print("  -", t.get("type"), (t.get("url") or "")[:100])
    for t in targets:
        if t.get("type") in ("page", "webview", "background_page"):
            await inspect_target(t)


if __name__ == "__main__":
    asyncio.run(main())
