# -*- coding: utf-8 -*-
"""进巅峰→单次匹配→静默排队等待对手（不重发 45139，避免重置队列）。

用法: python wait_match.py [server_ip:port] [mode] [peak_field] [wait_seconds]
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

import os
UID = int(os.environ.get("WAIT_UID", "916411792"))
CRED = os.environ.get("WAIT_CRED", r"E:\seer研究室\work\cred_small_fresh.json")


def main():
    server = sys.argv[1] if len(sys.argv) > 1 else "101.35.207.167:1278"
    mode = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    field = int(sys.argv[3]) if len(sys.argv) > 3 else mode
    wait_s = float(sys.argv[4]) if len(sys.argv) > 4 else 300.0
    host, port = server.rsplit(":", 1)
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("refresh fail", err)
        return 1
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]
    C.gateway_handshake(tok, uid=UID)
    sess, _ = C.game_login(tok, (host, int(port)), uid=UID, timeout=20.0)
    print("login ok", server, "init", len(sess.init_body), flush=True)
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
    for f in tpl["frames"][:8]:
        C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
        time.sleep(0.03)
    time.sleep(0.3)
    C.send_cmd(sess, 43706)
    buf = b""

    def pump(sec):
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
                    info = fc.unpack_frame(buf[i:i + ln], sess.key)
                except Exception:
                    i += ln
                    continue
                i += ln
                out.append((info.get("cmd"), info.get("body") or b""))
            buf = buf[i:] if i else buf
        return out, False

    frames, _ = pump(4.0)
    print("init push", len(frames), flush=True)
    warm = [
        (45798, bytes.fromhex(
            "000000130000000100000002000000030000006400000005000000060000000700000008"
            "000000090000002c0000000e000000690000003300000014000000660000001b0000001c"
            "0000001d0000001e")),
        (45777, b""), (45824, (0).to_bytes(4, "big")), (45773, b""),
        (47342, b""), (47343, b""), (47309, b""), (47334, b""), (47335, b""),
    ]
    for cmd, body in warm:
        C.send_cmd(sess, cmd, body)
        time.sleep(0.1)
    got, _ = pump(2.0)
    print("warm responses", len(got), flush=True)
    t0 = time.time()
    C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + field.to_bytes(4, "big"))
    acked = False
    matched = None
    sent39 = 0.0
    print("waiting match up to %.0fs (mode=%d field=%d) ..." % (wait_s, mode, field), flush=True)
    while time.time() - t0 < wait_s:
        got, closed = pump(0.5)
        for c, b in got:
            if c == 45137 and not acked:
                acked = True
                print("%6.2fs 45137 ack body=%s -> world queries then 45139" % (time.time() - t0, b.hex()), flush=True)
                C.send_cmd(sess, 42399, bytes.fromhex("00000004001a34cb001a34cc001a5903001a53d2"))
                time.sleep(0.08)
                C.send_cmd(sess, 41206, bytes.fromhex("000000030000002f0000004c0000004d"))
                time.sleep(0.16)
                C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + mode.to_bytes(4, "big") + b"\x00" * 4)
                sent39 = time.time()
            elif c == 45139:
                print("%6.2fs S2C 45139 body=%s" % (time.time() - t0, b.hex()), flush=True)
            elif c in (45141, 45143, 45144, 2501, 2503, 2504):
                print("%6.2fs ★ S2C %d len=%d %s" % (time.time() - t0, c, len(b), b.hex()[:100]), flush=True)
                if c in (45141, 45143):
                    matched = c
            elif c == 46046 and len(b) == 8:
                pass
        if closed:
            print("closed")
            break
        if matched:
            print("MATCHED! 继续观察 30 秒后续帧...")
            got, closed = pump(30)
            for c, b in got:
                print("  post S2C %-6d len=%d %s" % (c, len(b), b.hex()[:80]), flush=True)
            break
        if acked:
            for k in ("00000cea", "00000ceb", "00000cec", "00000cfb"):
                C.send_cmd(sess, 46046, bytes.fromhex("00000001" + k))
                time.sleep(0.03)
            time.sleep(0.9)
    print("done matched=", matched, flush=True)
    try:
        sess.sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
