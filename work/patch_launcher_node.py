# -*- coding: utf-8 -*-
"""连接 SeerLauncher 主进程 Node inspector(9228)，挂 https/http 请求日志钩子。

把主进程发出的所有 HTTPS/HTTP 请求（含响应体前 4KB）写入
E:\\seer研究室\\work\\launcher_http_log.txt
"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9228
LOG = r"E:\seer研究室\work\launcher_http_log.txt"

PATCH_JS = r"""
(function(){
  try {
    var R = (typeof require !== 'undefined') ? require : process.mainModule.require;
    var fs = R('fs');
    var path = %s;
    fs.writeFileSync(path, '');
    function log(line){
      try { fs.appendFileSync(path, line + '\n'); } catch(e) {}
    }
    function hook(modName, label){
      try {
        var mod = R(modName);
        var orig = mod.request;
        mod.request = function(){
          var args = Array.prototype.slice.call(arguments);
          var opt = args[0];
          var info = {};
          try {
            if (typeof opt === 'string') { info.url = opt; }
            else {
              info.host = opt.host || opt.hostname;
              info.path = opt.path;
              info.method = opt.method || 'GET';
              info.headers = opt.headers;
            }
          } catch(e) {}
          log('[' + label + ' REQ] ' + new Date().toISOString() + ' ' + JSON.stringify(info));
          var req = orig.apply(this, args);
          try {
            req.on('response', function(res){
              var chunks = [];
              res.on('data', function(c){ chunks.push(Buffer.from(c)); });
              res.on('end', function(){
                var body = '';
                try { body = Buffer.concat(chunks).toString('utf8').slice(0, 4000); } catch(e) {}
                log('[' + label + ' RESP] ' + res.statusCode + ' ' + body);
              });
            });
          } catch(e) {}
          return req;
        };
        return modName + ':ok';
      } catch(e) { return modName + ':' + e; }
    }
    var out = [];
    out.push(hook('https','HTTPS'));
    out.push(hook('http','HTTP'));
    try {
      var electron = R('electron');
      if (electron && electron.net && electron.net.request) {
        var origNet = electron.net.request;
        electron.net.request = function(opt){
          try { log('[NET REQ] ' + JSON.stringify(opt)); } catch(e) {}
          var req = origNet.call(electron.net, opt);
          try {
            req.on('response', function(res){
              var chunks = [];
              res.on('data', function(c){ chunks.push(Buffer.isBuffer(c)? c : Buffer.from(c)); });
              res.on('end', function(){
                var body='';
                try { body = Buffer.concat(chunks).toString('utf8').slice(0,4000); } catch(e){}
                log('[NET RESP] ' + res.statusCode + ' ' + body);
              });
            });
          } catch(e) {}
          return req;
        };
        out.push('electron.net:ok');
      }
    } catch(e) { out.push('electron.net:' + e); }
    return out.join(' | ');
  } catch(e) { return 'PATCH ERROR ' + e; }
})()
""" % json.dumps(LOG, ensure_ascii=False)


async def main():
    data = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d/json/list" % PORT, timeout=5).read().decode())
    if not data:
        print("no inspector target")
        return 1
    ws_url = data[0]["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    print("connecting:", ws_url)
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

    async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
        await call(ws, "Runtime.enable")
        res = await call(ws, "Runtime.evaluate", {
            "expression": PATCH_JS, "returnByValue": True, "awaitPromise": False})
        val = (res.get("result") or {}).get("value")
        print("patch result:", val)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
