# -*- coding: utf-8 -*-
"""实验：回放真实客户端(主号 6v6 会话)的完整 init 序列，再 45137/45139，看是否能正常入队匹配。

序列来源：flash_bidi_5444.txt（主号同一账号的真实客户端会话，22:28:14 登录 ~ 22:28:30 首次 45137）
  - 跳过加密登录帧（cmd 1145262401，由我们自己的 game_login 完成）
  - 其余 C2S 帧按原时间顺序回放，每帧之间留 40ms 并读取服务器帧
"""
import json
import re
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

UID = 919067599
CRED = r"E:\seer研究室\work\cred_919067599_fresh.json"
CAP = r"E:\seer研究室\work\flash_bidi_5444.txt"
PAT = re.compile(r"(\d\d:\d\d:\d\d(?:\.\d+)?) (C2S|S2C) (\d+)\s+len=(\d+)\s*([0-9a-f]*)")


def load_seq():
    seq = []
    for line in open(CAP, encoding="utf-8", errors="ignore"):
        m = PAT.search(line)
        if m:
            seq.append((m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), m.group(5)))
    first = next(i for i, x in enumerate(seq) if x[2] == 45137 and x[1] == "C2S")
    out = []
    for x in seq[:first]:
        if x[1] != "C2S":
            continue
        if x[2] in (1145262401, 45137):
            continue
        out.append((x[2], bytes.fromhex(x[4]) if x[4] else b""))
    return out


def pump(sess, buf, sec):
    end = time.time() + sec
    sess.sock.settimeout(0.05)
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


def main():
    seq = load_seq()
    print("回放帧数:", len(seq), flush=True)
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("refresh fail", err)
        return 1
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    cred["token"] = res["token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    C.gateway_handshake(res["token"], uid=UID)
    sess, _ = C.game_login(res["token"], ("101.35.207.167", 1278), uid=UID, timeout=15.0)
    print("login ok init", len(sess.init_body), flush=True)
    buf = b""
    nerr = 0
    for i, (cmd, body) in enumerate(seq):
        try:
            C.send_cmd(sess, cmd, body)
        except Exception as e:      # noqa: BLE001
            nerr += 1
            print("发送失败 #%d cmd=%d: %r" % (i, cmd, str(e)[:50]), flush=True)
            break
        time.sleep(0.04)
        fr, buf, closed = pump(sess, buf, 0.06)
        if closed:
            print("连接被关闭（第 %d 帧，cmd=%d）" % (i, cmd), flush=True)
            return 2
    print("回放完成（%d 帧，错误 %d），等待服务器处理 0.5s" % (len(seq), nerr), flush=True)
    pump(sess, buf, 0.5)
    # 45137
    C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
    a37 = None
    end = time.time() + 8
    while time.time() < end:
        fr, buf, closed = pump(sess, buf, 0.4)
        for c, b in fr:
            if c == 45137:
                a37 = b
        if a37 is not None or closed:
            break
    print("45137 ack:", a37.hex() if a37 is not None else "NONE", flush=True)
    if a37 is not None and len(a37) == 4:
        C.send_cmd(sess, 42399, bytes.fromhex("00000004001a34cb001a34cc001a5903001a53d2"))
        time.sleep(0.08)
        C.send_cmd(sess, 41206, bytes.fromhex("000000030000002f0000004c0000004d"))
        time.sleep(0.16)
        C.send_cmd(sess, 45139, (1).to_bytes(4, "big") + (2).to_bytes(4, "big") + b"\x00" * 4)
        t0 = time.time()
        opp = 0
        a39 = None
        end = time.time() + 20
        while time.time() < end:
            fr, buf, closed = pump(sess, buf, 0.7)
            for c, b in fr:
                if c == 45139:
                    a39 = b
                if c == 45141 and len(b) >= 8:
                    opp = int.from_bytes(b[4:8], "big")
            if opp or closed:
                break
        print("45139 ack=%s 对手=%s（%.1fs）" % (
            a39.hex() if a39 is not None else "NONE",
            ("%08X" % opp) if opp else "无", time.time() - t0), flush=True)
    try:
        sess.sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
