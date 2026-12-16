# -*- coding: utf-8 -*-
"""快速扫描：当前时段 45137 哪些 field 被接受，且 45139 后能否快速匹配（找 AI 练习赛模式）。

每个 field：登录(复用 token) -> 预热 -> 45137(field) -> 若 ack 4字节 -> 45139(1,2,0) -> 等 15 秒。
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


def login():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError(err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    cred["token"] = res["token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    C.gateway_handshake(res["token"], uid=UID)
    sess, _ = C.game_login(res["token"], ("101.35.207.167", 1278), uid=UID, timeout=15.0)
    buf = b""
    for f in TPL["frames"][:8]:
        C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
        time.sleep(0.03)
    time.sleep(0.3)
    C.send_cmd(sess, 43706)
    fr, buf, _ = pump(sess, buf, 2.5)
    for c, b in WARM:
        C.send_cmd(sess, c, b)
        time.sleep(0.07)
    pump(sess, buf, 0.8)
    return sess, buf


def test_field(field):
    sess, buf = login()
    try:
        C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + field.to_bytes(4, "big"))
        a37 = None
        end = time.time() + 8
        while time.time() < end:
            fr, buf, closed = pump(sess, buf, 0.4)
            for c, b in fr:
                if c == 45137:
                    a37 = b
            if a37 is not None or closed:
                break
        if not a37 or len(a37) != 4:
            return "45137 拒绝"
        C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + (2).to_bytes(4, "big") + b"\x00" * 4)
        t0 = time.time()
        opp = 0
        a39 = None
        end = time.time() + 15
        while time.time() < end:
            fr, buf, closed = pump(sess, buf, 0.7)
            for c, b in fr:
                if c == 45139:
                    a39 = b
                if c == 45141 and len(b) >= 8:
                    opp = int.from_bytes(b[4:8], "big")
            if opp or closed:
                break
        if opp:
            return "✅ 匹配 opp=%08X (%.1fs)" % (opp, time.time() - t0)
        return "入队ack=%s 无对手" % (a39.hex() if a39 is not None else "NONE")
    finally:
        try:
            sess.sock.close()
        except OSError:
            pass


def main():
    for field in (1, 2, 3, 4, 10, 11, 12, 13, 21, 107):
        try:
            r = test_field(field)
        except Exception as e:
            r = "异常 %r" % (str(e)[:70],)
        print("field=%-3d -> %s" % (field, r), flush=True)
        time.sleep(1.5)


if __name__ == "__main__":
    main()
