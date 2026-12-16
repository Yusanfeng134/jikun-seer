# -*- coding: utf-8 -*-
"""探测网关返回的每个游戏服：登录后 init 长度 / 宠物数，找出"数据完整"的服务器。

之前正常登录 init=7190、12 只宠物；迁移后某些服务器 init=6050、10 只（数据不全）。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402

UID = 919067599
CRED = r"E:\seer研究室\work\cred_919067599_fresh.json"


def main():
    cred = json.load(open(CRED, encoding="utf-8"))
    tok = cred["token"]
    try:
        host, servers = C.gateway_handshake(tok, uid=UID)
    except Exception as e:
        print("网关失败:", repr(e)[:100])
        return 1
    print("网关:", host, "候选:", servers, flush=True)
    if not servers:
        return 1
    for ip, port in servers:
        t0 = time.time()
        try:
            sess, _ = C.game_login(tok, (ip, int(port)), uid=UID, timeout=12.0)
            body = sess.init_body
            try:
                sess.sock.close()
            except OSError:
                pass
            print("%-18s:%-5d init=%-6d %.1fs" % (ip, port, len(body), time.time() - t0), flush=True)
        except Exception as e:
            print("%-18s:%-5d 失败 %s" % (ip, port, repr(e)[:60]), flush=True)
        time.sleep(0.8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
