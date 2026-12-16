# -*- coding: utf-8 -*-
"""探测 SeerLauncher 主进程 inspector 可用的 require 方式。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9228


async def main():
    data = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d/json/list" % PORT, timeout=5).read().decode())
    ws_url = data[0]["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    mid = 0

    async def call(ws, method, params=None):
        nonlocal mid
        mid += 1
        await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result") or {}

    exprs = [
        "typeof require",
        "typeof process",
        "typeof process.mainModule",
        "process.mainModule ? process.mainModule.filename : 'none'",
        "typeof module",
        "Object.keys(globalThis).slice(0,30).join(',')",
        "process.mainModule && typeof process.mainModule.require",
        "typeof globalThis.__non_webpack_require__",
        "typeof mainModule",
        "process.argv ? process.argv.join(' ') : ''",
        "process.resourcesPath",
    ]
    async with websockets.connect(ws_url, max_size=16 * 1024 * 1024) as ws:
        await call(ws, "Runtime.enable")
        for e in exprs:
            try:
                res = await call(ws, "Runtime.evaluate",
                                 {"expression": e, "returnByValue": True})
                v = (res.get("result") or {}).get("value")
                print("%-55s => %s" % (e[:55], v))
            except Exception as ex:  # noqa: BLE001
                print("%-55s => ERR %r" % (e[:55], str(ex)[:80]))


if __name__ == "__main__":
    asyncio.run(main())
