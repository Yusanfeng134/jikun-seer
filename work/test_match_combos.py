# -*- coding: utf-8 -*-
"""测试不同（服务器, 45137 field, 45139 matchType）组合的匹配回执，找出能真正进队的参数。

真实抓包证据：
  - 6v6 局：C2S 45137 body=(1,2)，C2S 45139 body=(1,2,0)
  - 3v3 局：C2S 45137 body=(1,11)，C2S 45139 body=(1,2,0)
所以怀疑 45139 的 matchType 恒为 2，与模式无关。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

UID = 919067599
CRED = r"E:\seer研究室\work\cred_919067599_fresh.json"
TPL = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
WARM = [
    (45798, bytes.fromhex(
        "0000001300000001000000020000000300000064000000050000000600000007"
        "00000008000000090000002c0000000e00000069000000330000001400000066"
        "0000001b0000001c0000001d0000001e")),
    (45777, b""), (45824, (0).to_bytes(4, "big")), (45773, b""),
    (47342, b""), (47343, b""), (47309, b""), (47334, b""), (47335, b""),
]


def refresh():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh fail: %s" % err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    cred["token"] = res["token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res["token"]


def pump(sess, buf, sec):
    end = time.time() + sec
    sess.sock.settimeout(0.2)
    out = []
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:
            continue
        if not d:
            return out, buf, True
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
            out.append((info["cmd"], info.get("body") or b""))
        buf = buf[i:] if i else buf
    return out, buf, False


def test(server, field, mt):
    host, port = server.rsplit(":", 1)
    tok = refresh()
    C.gateway_handshake(tok, uid=UID)
    sess, _ = C.game_login(tok, (host, int(port)), uid=UID, timeout=15.0)
    buf = b""
    for f in TPL["frames"][:8]:
        C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
        time.sleep(0.03)
    time.sleep(0.3)
    C.send_cmd(sess, 43706)
    pump(sess, buf, 3.0)
    buf = buf
    for c, b in WARM:
        C.send_cmd(sess, c, b)
        time.sleep(0.08)
    pump(sess, buf, 1.2)
    t0 = time.time()
    C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + field.to_bytes(4, "big"))
    a37 = None
    end = time.time() + 8
    while time.time() < end:
        fr, buf, closed = pump(sess, buf, 0.5)
        for c, b in fr:
            if c == 45137:
                a37 = b
        if a37 is not None or closed:
            break
    if not a37 or len(a37) != 4:
        try:
            sess.sock.close()
        except OSError:
            pass
        return "45137 被拒 body=%s" % (a37.hex() if a37 is not None else "NONE")
    C.send_cmd(sess, 42399, bytes.fromhex("00000004001a34cb001a34cc001a5903001a53d2"))
    time.sleep(0.08)
    C.send_cmd(sess, 41206, bytes.fromhex("000000030000002f0000004c0000004d"))
    time.sleep(0.16)
    C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + mt.to_bytes(4, "big") + b"\x00" * 4)
    t1 = time.time()
    a39 = None
    opp = 0
    end = time.time() + 25
    while time.time() < end:
        fr, buf, closed = pump(sess, buf, 0.5)
        for c, b in fr:
            if c == 45139:
                a39 = b
            if c == 45141 and len(b) >= 8:
                opp = int.from_bytes(b[4:8], "big")
        if opp or closed:
            break
        C.send_cmd(sess, 46046, bytes.fromhex("0000000100000cea"))
        time.sleep(0.9)
    try:
        sess.sock.close()
    except OSError:
        pass
    dt = time.time() - t1
    if opp:
        return "✅ 匹配成功 opp=%08X（%.1fs）" % (opp, dt)
    return "45139 ack=%s（%.0fs 无对手）" % (
        a39.hex() if a39 is not None else "NONE", dt)


def main():
    combos = []
    for server in ("101.35.207.167:1278",
                   "111.229.85.11:1279",
                   "111.229.85.11:1278",
                   "124.220.171.66:1278"):
        combos.append((server, 1, 2))
    combos.append(("101.35.207.167:1278", 1, 1))
    combos.append(("101.35.207.167:1278", 11, 2))
    for server, field, mt in combos:
        try:
            r = test(server, field, mt)
        except Exception as e:
            r = "异常 %r" % (str(e)[:80],)
        print("%-24s field=%-2d mt=%d -> %s" % (server, field, mt, r), flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
