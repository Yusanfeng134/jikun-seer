# -*- coding: utf-8 -*-
"""读取背包（43706）：打印 bag1（出战）/ bag2（仓库），并可选测试 41467 换位。"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")

import flash_crypto  # noqa: E402
import tmf_client as C  # noqa: E402
from seerproto import bags  # noqa: E402

UID = 119049465
CRED = r"E:\seer研究室\work\cred_119049465_fresh.json"


def read_frames(sess, seconds=2.0):
    out = []
    end = time.time() + seconds
    sess.sock.settimeout(0.4)
    buf = b""
    while time.time() < end:
        try:
            chunk = sess.sock.recv(65536)
        except Exception:  # noqa: BLE001
            continue
        if not chunk:
            break
        buf += chunk
        while len(buf) >= 4:
            ln = int.from_bytes(buf[:4], "big")
            if not (5 <= ln <= 8 * 1024 * 1024):
                buf = buf[1:]
                continue
            if len(buf) < ln:
                break
            fr, buf = buf[:ln], buf[ln:]
            try:
                info = flash_crypto.unpack_frame(fr, sess.key)
            except Exception:  # noqa: BLE001
                continue
            out.append((info["cmd"], info["body"]))
    return out


def decode_bag(body):
    info = bags.decode_backpack_response(body)
    bag = {}
    for g in info.get("groups") or []:
        which = (g.get("which") or "").lower()
        bag.setdefault(which, []).extend(g.get("pets") or [])
    return bag


def main():
    apply_swap = len(sys.argv) > 1 and sys.argv[1] == "--apply"
    cred = json.load(open(CRED, encoding="utf-8"))
    r, e = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not r:
        print("refresh fail:", e)
        return 1
    cred["token"] = r["token"]
    cred["refresh_token"] = r.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(CRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    gw = C.gateway_handshake(r["token"], uid=UID)
    cands = [(str(s[0]), int(s[1])) for s in (list(gw[1]) if gw and gw[1] else [])]
    sess = None
    for ip, port in cands[:3]:
        try:
            sess, _ = C.game_login(r["token"], (ip, port), uid=UID, timeout=10.0)
            break
        except Exception as ex:  # noqa: BLE001
            print("login fail", ip, port, repr(ex)[:60])
    if sess is None:
        print("登录失败")
        return 1
    print("登录成功")
    C.send_cmd(sess, 43706, b"")
    time.sleep(1.0)
    frames = read_frames(sess, 3.0)
    bag = None
    for cmd, body in frames:
        if cmd == 43706 and len(body) > 100:
            bag = decode_bag(body)
            break
    if not bag:
        print("未取到背包")
        return 1
    for which in ("bag1", "bag2"):
        pets = bag.get(which) or []
        print("--- %s: %d 只" % (which, len(pets)))
        for i, p in enumerate(pets):
            print("  [%d] ct=%s id=%s lv=%s hp=%s/%s" % (
                i, p.get("catchTime"), p.get("id"), p.get("level"),
                p.get("hp"), p.get("maxHp")))
    bag1 = [p for p in (bag.get("bag1") or [])]
    if apply_swap and len(bag1) >= 2:
        # 测试：交换出战第 1、2 位
        a = int(bag1[0]["catchTime"])
        b = int(bag1[1]["catchTime"])
        body = (3).to_bytes(4, "big") + a.to_bytes(4, "big") + b.to_bytes(4, "big")
        print("测试 41467 交换位置: %d <-> %d" % (a, b))
        C.send_cmd(sess, 41467, body)
        time.sleep(1.2)
        C.send_cmd(sess, 43706, b"")
        time.sleep(1.0)
        frames = read_frames(sess, 3.0)
        for cmd, body2 in frames:
            if cmd == 43706 and len(body2) > 100:
                bag2 = decode_bag(body2)
                print("交换后 bag1 顺序:", [p.get("catchTime") for p in (bag2.get("bag1") or [])])
                break
    try:
        sess.sock.close()
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
