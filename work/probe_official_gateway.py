# -*- coding: utf-8 -*-
"""用官方 unity-ip.txt 网关链做一次完整"登录→预匹配→排队"探针。

用法: python probe_official_gateway.py [gateway_host]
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


def main():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("refresh fail", err)
        return 1
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]

    hosts = C.fetch_official_gateways()
    print("official gateways:", hosts)
    if len(sys.argv) > 1:
        hosts = [(sys.argv[1], 1863)] + hosts
    import socket

    def gw_handshake_at(host, port, token_hex, uid=UID):
        token = bytes.fromhex(token_hex)
        sock = socket.create_connection((host, port), timeout=6.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            sock.sendall(C.gateway_frame(C.GW_CMD_HELLO, uid=uid))
            C.recv_frame(sock, 6.0)
            sock.sendall(C.gateway_frame(C.GW_CMD_TOKEN, token, uid=uid))
            C.recv_frame(sock, 6.0)
            sock.sendall(C.gateway_frame(C.GW_CMD_LIST, token, uid=uid))
            r = C.recv_frame(sock, 6.0)
        finally:
            try:
                sock.close()
            except OSError:
                pass
        if not r:
            raise RuntimeError("list no response")
        return C.parse_server_list(r[0])

    servers = []
    for gw in hosts:
        try:
            servers = gw_handshake_at(gw[0], gw[1], tok)
            print("gateway %s -> servers %s" % (gw, servers[:6]))
            if servers:
                break
        except Exception as e:
            print("gateway %s fail: %r" % (gw, str(e)[:80]))
    if not servers:
        print("all gateways failed")
        return 2

    sess = None
    used = None
    for srv in servers+hosts and servers:
        try:
            sess, _ = C.game_login(tok, srv, uid=UID, timeout=15.0)
            used = srv
            print("login ok", srv, "init", len(sess.init_body), "key", sess.key)
            break
        except Exception as e:
            print("login %s fail: %r" % (srv, str(e)[:70]))
    if sess is None:
        print("no game server accepted login")
        return 3
    # 真实序列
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
    matched = None
    buf = b""
    end = time.time() + 90
    sess.sock.settimeout(0.3)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:
            continue
        if not d:
            print("closed")
            break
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
            print("%7.2fs S2C %-6s len=%d %s" % (time.time() - t0, cmd, len(body), body.hex()[:80]))
            if cmd == 45137 and not sent139:
                lat = time.time() - t0
                C.send_cmd(sess, 45139, bytes.fromhex("000000010000000100000000"))
                sent139 = True
            if cmd in (45141, 45143):
                matched = cmd
                print("MATCH FRAME", cmd, body.hex())
            if cmd == 46046 and len(body) >= 32:
                uid2 = int.from_bytes(body[28:32], "big")
                if 0x01000000 <= uid2 != UID:
                    print("opp uid from 46046:", hex(uid2))
                    matched = cmd
        buf = buf[i:] if i else buf
        # 队列轮询
        if sent139:
            C.send_cmd(sess, 46046, QUERY46046)
            time.sleep(1.0)
    print("45137 ack latency:", ("%.2fs" % lat) if lat else "none")
    print("matched:", matched)
    try:
        sess.sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
