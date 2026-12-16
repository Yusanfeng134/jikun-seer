# -*- coding: utf-8 -*-
"""逐服探测：每次用新 token 登录一个游戏服，记录 init 长度/宠物数，找出账号角色数据所在的"正服"。

为什么每次要新 token：游戏 token 是一次性的，登录一个服后就被消费。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

UID = int(sys.argv[1]) if len(sys.argv) > 1 else 926097051
CRED = r"E:\seer研究室\work\cred_%d_fresh.json" % UID


def fresh_token():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh fail: %s" % err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    cred["token"] = res["token"]
    cred["token_ts"] = time.time()
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res["token"]


def main():
    tok = fresh_token()
    host, servers = C.gateway_handshake(tok, uid=UID)
    print("网关:", host, "服务器数:", len(servers), flush=True)
    results = []
    for ip, port in servers:
        try:
            tok2 = fresh_token()
        except Exception as e:
            print("%-18s:%-5d token 刷新失败 %s" % (ip, port, repr(e)[:50]), flush=True)
            continue
        try:
            sess, _ = C.game_login(tok2, (ip, int(port)), uid=UID, timeout=12.0)
            body = sess.init_body
            try:
                _end, pets = parse_pet_segments(body)
            except Exception:
                pets = []
            try:
                sess.sock.close()
            except OSError:
                pass
            print("%-18s:%-5d init=%-6d pets=%d" % (ip, port, len(body), len(pets)), flush=True)
            results.append((len(body), ip, port, len(pets)))
        except Exception as e:
            print("%-18s:%-5d 失败 %s" % (ip, port, repr(e)[:50]), flush=True)
        time.sleep(0.5)
    if results:
        results.sort(reverse=True)
        print("\n最佳服务器（init 最大）:", results[0], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
