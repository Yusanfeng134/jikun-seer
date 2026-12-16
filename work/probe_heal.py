# -*- coding: utf-8 -*-
"""探测游戏内回血协议：读取背包 HP → 尝试 2306/2310/2326 治疗 → 再读 HP 对比。

用法：python probe_heal.py <uid>
安全说明：2306/2310 是“治疗”类命令；2326 是“战斗外使用道具”，可能消耗 1 个药品。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")
sys.path.insert(0, r"E:\seer研究室\work")

import tmf_client as C  # noqa: E402
import flash_crypto as fc  # noqa: E402
from seerproto import bags as SB  # noqa: E402

WORK = r"E:\seer研究室\work"
# 抓包中出现的两个道具 ID（推测为体力药水类）
ITEM_IDS = [0x493F1, 0x493F2]


def pump(sess, buf, seconds):
    out = []
    end = time.time() + seconds
    sess.sock.settimeout(0.25)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except Exception:  # noqa: BLE001
            continue
        if not d:
            break
        buf += d
        i = 0
        while i + 4 <= len(buf):
            ln = int.from_bytes(buf[i:i + 4], "big")
            if ln < 17 or i + ln > len(buf):
                break
            try:
                info = fc.unpack_frame(buf[i:i + ln], sess.key)
            except Exception:  # noqa: BLE001
                i += ln
                continue
            i += ln
            out.append((info.get("cmd"), info.get("body") or b""))
        buf = buf[i:]
    return out, buf


def read_bag(sess, buf):
    C.send_cmd(sess, 43706, b"")
    frames, buf = pump(sess, buf, 4.0)
    for c, b in frames:
        if c == 43706:
            try:
                info = SB.decode_backpack_response(b)
            except Exception as e:  # noqa: BLE001
                print("  背包解析失败:", repr(str(e)[:80]))
                continue
            pets = []
            for g in info.get("groups") or []:
                for p in g.get("pets") or []:
                    pets.append(p)
            return pets, buf
    return None, buf


def show_pets(pets, title):
    print("  %s: %d 只" % (title, len(pets or [])))
    for p in (pets or [])[:15]:
        hp, mx = p.get("hp"), p.get("maxHp")
        flag = "" if (isinstance(hp, int) and isinstance(mx, int) and hp >= mx) else "  ← 未满"
        print("    %08X id=%-5s lv=%-4s hp=%s/%s%s"
              % (p.get("catchTime") or 0, p.get("id"), p.get("level"), hp, mx, flag))


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
    cred = json.load(open("%s\\cred_%d_fresh.json" % (WORK, uid), encoding="utf-8"))
    r, e = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
    if not r:
        print("refresh fail:", e)
        return 1
    if r.get("refresh_token"):
        cred["refresh_token"] = r["refresh_token"]
    json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                         encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = r["token"]
    gw = C.gateway_handshake(tok, uid=uid)
    cands = [(str(s[0]), int(s[1])) for s in (list(gw[1]) if gw and gw[1] else [])]
    sess = None
    for ip, port in cands[:4]:
        try:
            sess, _e = C.game_login(tok, (ip, port), uid=uid, timeout=10.0)
            buf = b""
            pump(sess, buf, 1.0)
            break
        except Exception:  # noqa: BLE001
            sess = None
            continue
    if sess is None:
        print("登录失败")
        return 1
    print("登录 OK %s:%s" % (ip, port))
    buf = b""
    pets, buf = read_bag(sess, buf)
    show_pets(pets, "治疗前")
    if not pets:
        print("无法读取背包")
        return 1
    damaged = [p for p in pets
               if isinstance(p.get("hp"), int) and isinstance(p.get("maxHp"), int)
               and p["hp"] < p["maxHp"]]
    if not damaged:
        print("当前宠物全满血，无法验证回血效果（仍尝试命令观察响应）")

    # 1) 2306 PET_CURE（全体治疗）
    print("\n尝试 2306 PET_CURE（空 body）")
    C.send_cmd(sess, 2306, b"")
    fr, buf = pump(sess, buf, 2.5)
    print("  响应:", [(c, len(b), b.hex()[:60]) for c, b in fr if c != 46046][:6])
    pets2, buf = read_bag(sess, buf)
    show_pets(pets2, "2306 后")

    # 2) 2310 PET_ONE_CURE（逐只）
    if damaged:
        p0 = damaged[0]
        print("\n尝试 2310 PET_ONE_CURE body=%08X" % p0["catchTime"])
        C.send_cmd(sess, 2310, int(p0["catchTime"]).to_bytes(4, "big"))
        fr, buf = pump(sess, buf, 2.5)
        print("  响应:", [(c, len(b), b.hex()[:60]) for c, b in fr if c != 46046][:6])
        pets3, buf = read_bag(sess, buf)
        show_pets(pets3, "2310 后")

    # 3) 2326 USE_PET_ITEM_OUT_OF_FIGHT（战斗外用药）
    if damaged:
        p0 = damaged[0]
        for iid in ITEM_IDS:
            body = int(p0["catchTime"]).to_bytes(4, "big") + iid.to_bytes(4, "big") + \
                (1).to_bytes(4, "big")
            print("\n尝试 2326 战斗外用药 item=%08X body=%s" % (iid, body.hex()))
            C.send_cmd(sess, 2326, body)
            fr, buf = pump(sess, buf, 2.5)
            print("  响应:", [(c, len(b), b.hex()[:60]) for c, b in fr if c != 46046][:6])
            pets4, buf = read_bag(sess, buf)
            show_pets(pets4, "2326 后")
    try:
        sess.sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
