# -*- coding: utf-8 -*-
"""监听 SeerLauncher 渲染进程(9229)的网络请求与 IPC，记录登录接口。

运行 240 秒，把捕获到的请求/响应写入 E:\\seer研究室\\work\\launcher_web_net.log
"""
import asyncio
import json
import time
import urllib.request

import websockets

PORT = 9229
LOG = r"E:\seer研究室\work\launcher_web_net.log"
DURATION = 240

HOOK_JS = r"""
(function(){
  var report = function(o){ try { console.log('@NET@' + JSON.stringify(o)); } catch(e){} };
  try {
    if (window.fetch) {
      var of = window.fetch;
      window.fetch = function(input, init){
        try {
          var url = (typeof input === 'string') ? input : (input && input.url);
          report({kind:'fetch-req', url: String(url), method:(init && init.method) || 'GET',
                  body: (init && init.body) ? String(init.body).slice(0,3000) : ''});
        } catch(e){}
        var p = of.apply(this, arguments);
        if (p && p.then) {
          p.then(function(resp){
            try {
              var c = resp.clone();
              c.text().then(function(t){
                report({kind:'fetch-resp', url: resp.url, status: resp.status,
                        body: String(t).slice(0,4000)});
              }).catch(function(){});
            } catch(e){}
          }).catch(function(){});
        }
        return p;
      };
    }
  } catch(e){ report({kind:'hook-err', where:'fetch', err:String(e)}); }
  try {
    var oo = XMLHttpRequest.prototype.open;
    var os = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function(m, u){
      this.__m = m; this.__u = u; return oo.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function(b){
      var self = this;
      try {
        report({kind:'xhr-req', method: self.__m, url: String(self.__u),
                body: b ? String(b).slice(0,3000) : ''});
      } catch(e){}
      try {
        self.addEventListener('load', function(){
          try {
            report({kind:'xhr-resp', url: String(self.__u), status: self.status,
                    body: String(self.responseText || '').slice(0,4000)});
          } catch(e){}
        });
      } catch(e){}
      return os.apply(this, arguments);
    };
  } catch(e){ report({kind:'hook-err', where:'xhr', err:String(e)}); }
  try {
    var origLog = console.log;
    // 记录 electron API 调用（如果暴露在 window 上）
    Object.keys(window).forEach(function(k){
      var v = window[k];
      if (v && typeof v === 'object' && /api|electron|bridge|ipc/i.test(k)) {
        report({kind:'api-object', name:k});
      }
    });
  } catch(e){}
  return 'hooked';
})()
"""


async def main():
    data = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d/json/list" % PORT, timeout=5).read().decode())
    pages = [t for t in data if t.get("type") == "page"]
    if not pages:
        print("no page target")
        return 1
    ws_url = pages[0]["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
    fh = open(LOG, "a", encoding="utf-8")
    fh.write("=== monitor start %s ===\n" % time.strftime("%H:%M:%S"))
    fh.flush()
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

    async def pump(ws):
        while True:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.3))
            except asyncio.TimeoutError:
                return
            method = msg.get("method")
            if method == "Runtime.consoleAPICalled":
                parts = []
                for a in msg.get("params", {}).get("args", []):
                    v = a.get("value")
                    if v is None:
                        v = a.get("description") or ""
                    parts.append(str(v))
                line = " ".join(parts)
                if "@NET@" in line or "login" in line.lower():
                    fh.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), line[:4000]))
                    fh.flush()
            elif method == "Network.requestWillBeSent":
                p = msg.get("params") or {}
                req = p.get("request") or {}
                url = req.get("url") or ""
                if any(k in url for k in ("61.com", "login", "token", "account")):
                    fh.write("[%s] NET-REQ %s %s %s\n"
                             % (time.strftime("%H:%M:%S"), req.get("method"), url,
                                (p.get("postData") or "")[:3000]))
                    fh.flush()
            elif method == "Network.responseReceived":
                p = msg.get("params") or {}
                resp = p.get("response") or {}
                url = resp.get("url") or ""
                if any(k in url for k in ("61.com", "login", "token", "account")):
                    fh.write("[%s] NET-RESP %s %s\n"
                             % (time.strftime("%H:%M:%S"), resp.get("status"), url))
                    fh.flush()
                    rid = p.get("requestId")
                    try:
                        body = await call(ws, "Network.getResponseBody",
                                          {"requestId": rid})
                        text = body.get("body") or ""
                        fh.write("        BODY: %s\n" % text[:4000])
                        fh.flush()
                    except Exception:  # noqa: BLE001
                        pass

    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
        await call(ws, "Runtime.enable")
        await call(ws, "Network.enable")
        res = await call(ws, "Runtime.evaluate", {
            "expression": HOOK_JS, "returnByValue": True})
        print("hook:", (res.get("result") or {}).get("value"))
        end = time.time() + DURATION
        while time.time() < end:
            await pump(ws)
        fh.write("=== monitor end %s ===\n" % time.strftime("%H:%M:%S"))
        fh.close()
        print("monitor finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
