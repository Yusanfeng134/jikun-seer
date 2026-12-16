# -*- coding: utf-8 -*-
"""探测指定账号在**所有游戏服**的 init 数据规模（找有完整角色数据的"主服"）。

用法：python probe_uid_servers.py <uid>
输出：每服 init 字节数 / 宠物数 / 前几只宠 catchTime
"""
import json
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import tmf_client as C  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

WORK = r"E:\seer研究室\work"


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 916411792
    cred = json.load(open("%s\\cred_%d_fresh.json" % (WORK, uid), encoding="utf-8"))
    res, err = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("token 刷新失败:", err)
        return 1
    if res.get("refresh_token"):
        cred["refresh_token"] = res["refresh_token"]
        json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                             encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]

    _gw = C.gateway_handshake(tok, uid=uid)
    servers = list(_gw[1]) if _gw and _gw[1] else []
    cands = []
    for s in servers:
        try:
            cands.append((str(s[0]), int(s[1])))
        except Exception:
            pass
    print("网关候选 %d 个: %s" % (len(cands), cands))
    def _new_token():
        _r, _e = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
        if not _r:
            raise RuntimeError("refresh fail: %s" % _e)
        if _r.get("refresh_token"):
            cred["refresh_token"] = _r["refresh_token"]
            json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                                 encoding="utf-8"), ensure_ascii=False, indent=1)
        return _r["token"]

    best = None
    for i, (ip, port) in enumerate(cands, 1):
        try:
            tok = _new_token()
            sess2, _elapsed = C.game_login(tok, (ip, port), uid=uid, timeout=10.0)
            init_body = sess2.init_body
        except Exception as e:  # noqa: BLE001
            print("  %2d. %s:%s 登录失败: %r" % (i, ip, port, str(e)[:60]))
            continue
        try:
            _e, pets = parse_pet_segments(init_body)
        except Exception:
            pets = []
        print("  %2d. %s:%s init=%d pets=%d %s"
              % (i, ip, port, len(init_body), len(pets),
                 ["%08X" % p["catchTime"] for p in pets[:3]]))
        if best is None or len(pets) > best[0]:
            best = (len(pets), ip, port)
        try:
            sess2.sock.close()
        except Exception:
            pass
    print("最佳: %s:%s pets=%s" % (best[1], best[2], best[0]) if best else "无成功")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
