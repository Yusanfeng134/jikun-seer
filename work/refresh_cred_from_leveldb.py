# -*- coding: utf-8 -*-
"""从本机官方客户端 LevelDB 提取指定 uid 的最新 SDK token，刷新并生成 cred_<uid>_fresh.json。

用法: python refresh_cred_from_leveldb.py <uid>
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C  # noqa: E402

LEVELDB = os.path.expandvars(
    r"%USERPROFILE%\AppData\LocalLow\taomee\赛尔号\Vuplex.WebView\chromium-cache\Local Storage\leveldb")
PAT = re.compile(rb'\{[^{}]{0,400}?"expireDat"[^{}]{0,400}?\}')


def latest(uid):
    best = None
    for root, _dirs, files in os.walk(LEVELDB):
        for fn in files:
            if not (fn.endswith(".log") or fn.endswith(".ldb")):
                continue
            try:
                data = open(os.path.join(root, fn), "rb").read()
            except OSError:
                continue
            for m in PAT.finditer(data):
                try:
                    j = json.loads(m.group(0).decode("utf-8", "replace"))
                except Exception:
                    continue
                if str(j.get("uid")) != str(uid) or not j.get("refreshTokenString"):
                    continue
                exp = int(j.get("expireDat") or 0)
                if best is None or exp >= best["expireDat"]:
                    best = j
    return best


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 919067599
    rec = latest(uid)
    if not rec:
        print("❌ LevelDB 没找到 uid=%d 的 token，请先用官方启动器登录一次" % uid)
        return 1
    print("找到最新 token: expireDat=%s duid=%s rt=%s..."
          % (rec.get("expireDat"), rec.get("duid") or "", rec["refreshTokenString"][:12]))
    rt = rec["refreshTokenString"]
    duid = rec.get("duid") or "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"
    for appid in ("20210906002", "20230714002"):
        for d in (duid, "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"):
            res, err = C.refresh_token(str(uid), rt, d, appid)
            print("  appid=%s duid=%s -> %s %s" % (appid, d[:8], bool(res), err))
            if res:
                cred = {"uid": uid, "token": res["token"],
                        "refresh_token": res.get("refresh_token") or rt, "duid": d,
                        "token_ts": time.time()}
                out = r"E:\seer研究室\work\cred_%d_fresh.json" % uid
                json.dump(cred, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                print("✅ 已保存 %s（token=%s...）" % (out, res["token"][:12]))
                return 0
    print("❌ 刷新失败（token 已失效），需要重新登录该账号")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
