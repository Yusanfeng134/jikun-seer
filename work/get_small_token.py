# -*- coding: utf-8 -*-
"""从本机官方客户端缓存提取指定 uid 的最新 taomee SDK token 并刷新为可用的 refresh 凭证。

用法：
  python get_small_token.py           # 默认 uid=916411792（小号）
  python get_small_token.py 919067599
输出：cred_small_fresh.json（与 cred_fresh.json 同结构）
"""
import json
import os
import re
import sys

sys.path.insert(0, r"C:\pktcap\client")
from try_all_refresh import refresh  # noqa: E402

LEVELDB = os.path.expandvars(
    r"%USERPROFILE%\AppData\LocalLow\taomee\赛尔号\Vuplex.WebView\chromium-cache\Local Storage\leveldb")
OUT = r"E:\seer研究室\work\cred_small_fresh.json"
PAT = re.compile(rb'\{[^{}]{0,400}?"expireDat"[^{}]{0,400}?\}')


def collect(uid: int):
    rows = []
    for root, _dirs, files in os.walk(LEVELDB):
        for fn in files:
            if not (fn.endswith(".log") or fn.endswith(".ldb") or fn.endswith(".ldb")):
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
                if str(j.get("uid")) == str(uid) and j.get("refreshTokenString"):
                    rows.append(j)
    return rows


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 916411792
    rows = collect(uid)
    print("uid=%d 的 token 记录: %d 条" % (uid, len(rows)))
    if not rows:
        print("❌ 没找到该账号的 SDK token —— 请先用官方客户端/雷小伊登录一次该账号")
        return 1
    rows.sort(key=lambda j: int(j.get("expireDat", 0)))
    for j in rows[-3:]:
        print("  expireDat=%s rt=%s… token=%s…" % (
            j.get("expireDat"), j.get("refreshTokenString", "")[:8],
            j.get("tokenString", "")[:8]))
    newest = rows[-1]
    rt = newest["refreshTokenString"]
    # 尝试刷新（appid 两种都试）
    for appid in ("20210906002", "20230714002"):
        res, err = refresh(str(uid), rt, newest.get("duid") or "", appid)
        if res:
            res.setdefault("uid", uid)
            json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print("✅ 刷新成功 token=%s… new_rt=%s… → %s"
                  % (res["token"][:10], (res.get("refresh_token") or "")[:10], OUT))
            return 0
        print("  appid=%s 刷新失败: %s" % (appid, err))
    print("❌ 该 token 刷新失败（可能已失效），请重新登录该账号")
    return 1


if __name__ == "__main__":
    sys.exit(main())
