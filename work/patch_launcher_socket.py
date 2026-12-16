# -*- coding: utf-8 -*-
"""在主进程(9228)挂 Socket.write / BrowserWindow.loadURL 钩子：
- 记录启动器与游戏(Unity)之间本地 socket 传输的内容（token 就在里面）
- 记录启动器打开的登录窗口 URL
"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9228
LOG = r"E:\seer研究室\work\launcher_socket.log"

PATCH = r"""
(function(){
  try {
    var R = (typeof require !== 'undefined') ? require : process.mainModule.require;
    var fs = R('fs');
    var path = %s;
    try { fs.writeFileSync(path, ''); } catch(e) {}
    function log(s){ try { fs.appendFileSync(path, s + '\n'); } catch(e) {} }
    var out = [];
    try {
      var electron = R('electron');
      if (electron && electron.BrowserWindow &&
          !electron.BrowserWindow.prototype.__seerLogged) {
        var origLoad = electron.BrowserWindow.prototype.loadURL;
        electron.BrowserWindow.prototype.loadURL = function(url){
          log('[WIN loadURL] ' + String(url));
          return origLoad.apply(this, arguments);
        };
        electron.BrowserWindow.prototype.__seerLogged = true;
        out.push('window:ok');
      }
    } catch(e){ out.push('window:' + e); }
    try {
      var net = R('net');
      if (net && net.Socket && !net.Socket.prototype.__seerHooked) {
        var ow = net.Socket.prototype.write;
        net.Socket.prototype.write = function(data){
          try {
            var b = Buffer.isBuffer(data) ? data : Buffer.from(String(data));
            var txt = b.toString('utf8');
            var hex = b.toString('hex');
            var lp = this.localPort || '', rp = this.remotePort || '';
            log('[SOCK write] local=' + lp + ' remote=' + rp + ' len=' + b.length +
                ' txt=' + txt.slice(0, 800) + ' hex=' + hex.slice(0, 1200));
          } catch(e){}
          return ow.apply(this, arguments);
        };
        net.Socket.prototype.__seerHooked = true;
        out.push('socket:ok');
      }
    } catch(e){ out.push('socket:' + e); }
    return out.join(' | ');
  } catch(e) { return 'ERR ' + e; }
})()
""" % json.dumps(LOG, ensure_ascii=False)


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

    async with websockets.connect(ws_url, max_size=16 * 1024 * 1024) as ws:
        await call(ws, "Runtime.enable")
        res = await call(ws, "Runtime.evaluate",
                         {"expression": PATCH, "returnByValue": True})
        print("patch:", (res.get("result") or {}).get("value"))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
