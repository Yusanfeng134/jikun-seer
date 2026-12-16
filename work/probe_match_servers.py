# -*- coding: utf-8 -*-
"""遍历指定网关返回的各游戏服务器，逐个做"进巅峰→匹配"探针，找出能秒配的服务器。

用法: python probe_match_servers.py [gateway_ip:port ...]
默认网关: 111.229.85.11:1863 101.35.207.167:1863 101.43.19.60:1863 124.220.171.66:1863
"""
import json
import socket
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

DEFAULT_GW = ["111.229.85.11:1863", "101.35.207.167:1863",
              "101.43.19.60:1863", "124.220.171.66:1863"]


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


def refresh():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh fail: %s" % err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res["token"]


def probe(sess, seconds=25):
    """发真实客户端序列并排队，返回 (45137延迟, 匹配发现, 日志行)。"""
    t0 = time.time()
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
    C.send_cmd(sess, 45137, bytes.fromhex("0000000100000001"))
    lat = None
    sent139 = False
    matched = False
    log = []
    buf = b""
    end = time.time() + seconds
    sess.sock.settimeout(0.25)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:
            d = None
        if d == b"":
            log.append("closed")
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
                    log.append("45137 ack %.2fs -> 45139" % lat)
                if cmd in (45141, 45143):
                    matched = True
                    log.append("MATCH S2C %s %s" % (cmd, body.hex()[:60]))
                if cmd == 46046 and len(body) >= 32:
                    u = int.from_bytes(body[28:32], "big")
                    if 0x01000000 <= u != UID:
                        matched = True
                        log.append("opp uid %08X (46046)" % u)
            buf = buf[i:] if i else buf
        if sent139:
            C.send_cmd(sess, 46046, QUERY46046)
            time.sleep(1.0)
    try:
        sess.sock.close()
    except OSError:
        pass
    return lat, matched, log


def main():
    gws = sys.argv[1:] or DEFAULT_GW
    tok = refresh()
    for gw in gws:
        try:
            host, port = gw.rsplit(":", 1)
            servers = gw_handshake_at(host, int(port), tok)
        except Exception as e:
            print("gateway %s fail: %r" % (gw, str(e)[:80]))
            continue
        print("gateway %s -> %d servers: %s" % (gw, len(servers), servers[:8]))
        for srv in servers:
            try:
                tok = refresh()
                sess, _ = C.game_login(tok, srv, uid=UID, timeout=12.0)
            except Exception as e:
                print("  login %s fail: %r" % (srv, str(e)[:60]))
                continue
            print("  login OK %s init=%d key=%r" % (srv, len(sess.init_body), sess.key))
            try:
                lat, matched, log = probe(sess)
            except Exception as e:
                print("  probe error: %r" % (str(e)[:80]))
                continue
            print("  probe: 45137=%s matched=%s %s" % (
                ("%.2fs" % lat) if lat else "none", matched, " | ".join(log[:6])))
            if matched:
                print("*** 找到可匹配服务器: %s ***" % (srv,))
                return 0
    print("未找到可匹配服务器")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
