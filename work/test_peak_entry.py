# -*- coding: utf-8 -*-
"""检验 45137 是否被服务端接受：先做巅峰面板预热（47342/47343/47309/47334/47335）再进巅峰。

用法: python test_peak_entry.py [server_ip:port] [mode]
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
SERVER = ("101.35.207.167", 1278)


def main():
    global SERVER
    if len(sys.argv) > 1:
        host, port = sys.argv[1].rsplit(":", 1)
        SERVER = (host, int(port))
    mode = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("refresh fail", err)
        return 1
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]
    C.gateway_handshake(tok, uid=UID)
    sess, _ = C.game_login(tok, SERVER, uid=UID, timeout=20.0)
    print("login ok", SERVER, "init", len(sess.init_body))
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
    for f in tpl["frames"][:8]:
        C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
        time.sleep(0.03)
    time.sleep(0.3)
    C.send_cmd(sess, 43706)

    buf = b""

    def pump(sec, key):
        nonlocal buf
        end = time.time() + sec
        sess.sock.settimeout(0.2)
        out = []
        while time.time() < end:
            try:
                d = sess.sock.recv(65536)
            except Exception:
                continue
            if not d:
                return out, True
            buf += d
            i = 0
            while i + 4 <= len(buf):
                ln = int.from_bytes(buf[i:i + 4], "big")
                if ln < 17 or i + ln > len(buf):
                    break
                try:
                    info = fc.unpack_frame(buf[i:i + ln], key)
                except Exception:
                    i += ln
                    continue
                i += ln
                out.append((info.get("cmd"), info.get("body") or b""))
            buf = buf[i:] if i else buf
        return out, False

    frames, closed = pump(4.0, sess.key)
    print("init pushes:", [(c, len(b)) for c, b in frames][:12], "closed", closed)
    # 巅峰面板预热 + 模式数据（对齐 Flash 客户端 22:28:17-19 的顺序）
    warm = [
        (45798, bytes.fromhex("000000130000000100000002000000030000006400000005000000060000000700000008000000090000002c0000000e000000690000003300000014000000660000001b0000001c0000001d0000001e")),
        (45777, b""),
        (45824, (0).to_bytes(4, "big")),
        (45773, b""),
        (47342, b""), (47343, b""), (47309, b""),
        (47334, b""), (47335, b""),
    ]
    for cmd, body in warm:
        C.send_cmd(sess, cmd, body)
        got, closed = pump(1.2, sess.key)
        print("warm %d ->" % cmd, [(c, len(b)) for c, b in got][:6], "closed", closed)
        if closed:
            break
    # 进巅峰
    t0 = time.time()
    C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + int(sys.argv[3] if len(sys.argv)>3 else mode).to_bytes(4, "big"))
    acked = None
    while time.time() - t0 < 120:
        got, closed = pump(0.5, sess.key)
        for c, b in got:
            print("%6.2fs S2C %-6d len=%d %s" % (time.time() - t0, c, len(b), b.hex()[:80]))
            if c == 45137:
                acked = b
        if acked is not None or closed:
            break
    print("45137 response:", acked.hex() if acked else "none/closed")
    if acked is not None:
        C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + mode.to_bytes(4, "big") + b"\x00" * 4)
        t1 = time.time()
        _last39 = time.time()
        while time.time() - t1 < 300:
            got, closed = pump(0.5, sess.key)
            for c, b in got:
                print("%6.2fs S2C %-6d len=%d %s" % (time.time() - t1, c, len(b), b.hex()[:80]))
                if c in (45139, 45141, 45143):
                    print("MATCH SIGNAL", c, b.hex())
            if closed:
                break
            if time.time() - _last39 > 20.0:
                C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + mode.to_bytes(4, "big") + b"\x00" * 4)
                _last39 = time.time()
            for _k in ("00000cea", "00000ceb", "00000cfb", "00000cec"):
                C.send_cmd(sess, 46046, bytes.fromhex("00000001" + _k))
                time.sleep(0.05)
            time.sleep(0.9)
    try:
        sess.sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
