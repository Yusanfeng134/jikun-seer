# -*- coding: utf-8 -*-
"""探测账号：登录 + 43706 背包查询，统计背包宠物数（区分 init 不完整 vs 账号状态异常）。

用法：python probe_bag.py <uid> [ip:port]
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import tmf_client as C  # noqa: E402
import flash_crypto as fc  # noqa: E402

WORK = r"E:\seer研究室\work"
try:
    from seerproto import bags as SB
except Exception:  # noqa: BLE001
    SB = None


def read_frames(sess, seconds):
    out = []
    buf = getattr(sess, "_probe_buf", b"")
    end = time.time() + seconds
    sess.sock.settimeout(0.2)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:  # noqa: BLE001
            continue
        if not d:
            break
        buf += d
        i = 0
        while i + 4 <= len(buf):
            ln = int.from_bytes(buf[i:i + 4], "big")
            if ln < 17 or i + ln > len(buf):
                break
            try:
                info = fc.unpack_frame(buf[i:i + ln], sess.key)
            except Exception:  # noqa: BLE001
                i += ln
                continue
            i += ln
            out.append((info.get("cmd"), info.get("body") or b""))
        buf = buf[i:]
    sess._probe_buf = buf
    return out


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 916411792
    cred = json.load(open("%s\\cred_%d_fresh.json" % (WORK, uid), encoding="utf-8"))

    def new_token():
        r, e = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
        if not r:
            raise RuntimeError("refresh fail: %s" % e)
        if r.get("refresh_token"):
            cred["refresh_token"] = r["refresh_token"]
        json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                             encoding="utf-8"), ensure_ascii=False, indent=1)
        return r["token"]

    tok = new_token()
    _gw = C.gateway_handshake(tok, uid=uid)
    cands = [(str(s[0]), int(s[1])) for s in (list(_gw[1]) if _gw and _gw[1] else [])]
    if len(sys.argv) > 2:
        ip, port = sys.argv[2].rsplit(":", 1)
        cands = [(ip, int(port))]

    for ip, port in cands[:3]:
        tok = new_token()
        try:
            sess, _e = C.game_login(tok, (ip, port), uid=uid, timeout=10.0)
        except Exception as e:  # noqa: BLE001
            print("%s:%s 登录失败: %r" % (ip, port, str(e)[:70]))
            continue
        print("%s:%s 登录成功 init=%d" % (ip, port, len(sess.init_body)))
        C.send_cmd(sess, 43706, b"")
        got = False
        for _ in range(3):
            frames = read_frames(sess, 3.0)
            for c, b in frames:
                if c == 43706:
                    got = True
                    if SB:
                        try:
                            info = SB.decode_backpack_response(b)
                            groups = info.get("groups") or []
                            n = sum(len(g.get("pets") or []) for g in groups)
                            print("  43706 解析: groups=%d pets=%d" % (len(groups), n))
                            for g in groups[:4]:
                                for p in (g.get("pets") or [])[:5]:
                                    print("    pet id=%-5s catchTime=%08X level=%-4s name=%s"
                                          % (p.get("id"), p.get("catchTime") or 0,
                                             p.get("level"), p.get("name")))
                        except Exception as e:  # noqa: BLE001
                            print("  43706 解析失败: %r" % (str(e)[:100],))
                    break
            if got:
                break
        if not got:
            print("  未收到 43706 响应")
        try:
            sess.sock.close()
        except Exception:  # noqa: BLE001
            pass
        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
