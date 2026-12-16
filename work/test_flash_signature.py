# -*- coding: utf-8 -*-
"""用 Flash 客户端的登录体签名块替换 "unknown"，测试是否能拿到 Flash 客户端待遇（秒配）。

用法: python test_flash_signature.py [server_ip:port ...]
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

UID = 916411792
CRED = r"E:\seer研究室\work\cred_small_fresh.json"
QUERY46046 = bytes.fromhex(
    "000000120001e77f000040f1000040f200000cea00000ceb00000cec00000ced00000cef"
    "00000cf200000cfb0001e7800001e7810001e7760001e7770001e77e0001895100003c5500001b00")
FLASH_SIG = bytes.fromhex("974c8081b40f5f02b2101012566a4807")
SERVERS = ["124.220.171.66:1248", "101.35.207.167:1284", "101.35.207.167:1233"]


def make_body(kind):
    base = bytearray(C.LOGIN_BODY_TEMPLATE)
    if kind == "flash":
        base[16:32] = FLASH_SIG
    elif kind == "unknown":
        pass
    elif kind == "flashpad":
        base[16:32] = FLASH_SIG
        base[32:80] = b"\x00" * 48
    return bytes(base)


def refresh():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh fail: %s" % err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res["token"]


def login_with(kind, server):
    body = make_body(kind)
    orig = C.LOGIN_BODY_TEMPLATE
    C.LOGIN_BODY_TEMPLATE = body
    try:
        tok = refresh()
        C.gateway_handshake(tok, uid=UID)
        sess, _ = C.game_login(tok, server, uid=UID, timeout=20.0)
        return sess
    finally:
        C.LOGIN_BODY_TEMPLATE = orig


def probe(sess, seconds=45, label=""):
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
    for f in tpl["frames"][:8]:
        C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
        time.sleep(0.03)
    time.sleep(0.3)
    C.send_cmd(sess, 43706)
    time.sleep(4.2)
    C.send_cmd(sess, 46046, QUERY46046)
    time.sleep(0.1)
    C.send_cmd(sess, 47136)
    time.sleep(0.1)
    C.send_cmd(sess, 46046, QUERY46046)
    time.sleep(0.1)
    t0 = time.time()
    C.send_cmd(sess, 45137, bytes.fromhex("0000000100000001"))
    lat = None
    sent139 = False
    matched = []
    buf = b""
    end = time.time() + seconds
    sess.sock.settimeout(0.25)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:
            d = None
        if d == b"":
            print(label, "closed")
            break
        if d:
            buf += d
            i = 0
            while i + 4 <= len(buf):
                ln = int.from_bytes(buf[i:i + 4], "big")
                if ln < 17 or i + ln > len(buf):
                    break
                try:
                    info = fc.unpack_frame(buf[i:i + ln], sess.key)
                except Exception:
                    i += ln
                    continue
                i += ln
                cmd = info.get("cmd")
                body = info.get("body") or b""
                if cmd == 45137 and not sent139:
                    lat = time.time() - t0
                    C.send_cmd(sess, 45139, bytes.fromhex("000000010000000100000000"))
                    sent139 = True
                if cmd in (45141, 45143):
                    matched.append((cmd, body.hex()[:40]))
                if cmd == 46046 and len(body) >= 32:
                    u = int.from_bytes(body[28:32], "big")
                    if 0x01000000 <= u != UID:
                        matched.append(("uid", "%08X" % u))
            buf = buf[i:] if i else buf
        if sent139:
            C.send_cmd(sess, 46046, QUERY46046)
            time.sleep(1.0)
    print("%s 45137=%s matched=%s" % (label, ("%.2fs" % lat) if lat else "none", matched[:4]))
    try:
        sess.sock.close()
    except OSError:
        pass
    return lat, matched


def main():
    servers = sys.argv[1:] or SERVERS
    for srv in servers:
        host, port = srv.rsplit(":", 1)
        srv_t = (host, int(port))
        for kind in ("flash", "unknown"):
            try:
                sess = login_with(kind, srv_t)
            except Exception as e:
                print("%s %s login fail: %r" % (kind, srv, str(e)[:70]))
                continue
            print("%s %s login OK init=%d key=%r" % (kind, srv, len(sess.init_body), sess.key))
            try:
                probe(sess, label="[%s %s]" % (kind, srv))
            except Exception as e:
                print("probe error", repr(str(e)[:80]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
