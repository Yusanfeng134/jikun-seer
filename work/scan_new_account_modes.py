# -*- coding: utf-8 -*-
"""扫描新账号可用的巅峰 fightType（45137 第二字段）与服务器。

用法: python scan_new_account_modes.py <uid>
每个字段独立登录一次，发预热+45137，记录回执；发现 body=4 字节即视为可进巅峰。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

WARM = [
    (45798, bytes.fromhex(
        "000000130000000100000002000000030000006400000005000000060000000700000008"
        "000000090000002c0000000e000000690000003300000014000000660000001b0000001c"
        "0000001d0000001e")),
    (45777, b""), (45824, (0).to_bytes(4, "big")), (45773, b""),
    (47342, b""), (47343, b""), (47309, b""), (47334, b""), (47335, b""),
]
FIELDS = [5, 6, 7, 8, 9, 10, 13, 21, 107]


def run_one(uid, cred_path, field, server=None):
    cred = json.load(open(cred_path, encoding="utf-8"))
    res, err = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        return ("refresh_fail", err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(cred_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]
    gw, servers = C.gateway_handshake(tok, uid=uid)
    srv = server or (servers[0] if servers else None)
    if not srv:
        return ("no_server", None)
    sess, _ = C.game_login(tok, srv, uid=uid, timeout=20.0)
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

    pump(3.0)
    for c, b in WARM:
        C.send_cmd(sess, c, b)
        time.sleep(0.1)
    pump(1.5)
    t0 = time.time()
    C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + field.to_bytes(4, "big"))
    resp = None
    while time.time() - t0 < 10:
        fr, closed = pump(0.5)
        for c, b in fr:
            if c == 45137:
                resp = b
                break
        if resp is not None or closed:
            break
    try:
        sess.sock.close()
    except OSError:
        pass
    return ("ok" if resp is not None and len(resp) == 4 else ("empty" if resp is not None else "none"),
            (srv, resp.hex() if resp is not None else None))


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
    cred_path = r"E:\seer研究室\work\cred_%d_fresh.json" % uid
    print("uid", uid, "cred", cred_path, flush=True)
    for f in FIELDS:
        try:
            status, info = run_one(uid, cred_path, f)
        except Exception as e:
            status, info = "error", str(e)[:80]
        print("field=%-3d -> %-6s %s" % (f, status, info), flush=True)
        if status == "ok":
            print("*** field=%d 可用（45137 被接受）***" % f, flush=True)
            return 0
        time.sleep(3)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
