# -*- coding: utf-8 -*-
"""测试 41467 换阵容协议：1) 出战位交换（op=3?）2) 出战↔仓库交换（op=1）。
用法：python test_41467.py <uid> [--apply]
"""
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


def read_bag(sess):
    C.send_cmd(sess, 43706, b"")
    time.sleep(1.0)
    for cmd, body in read_frames(sess, 3.0):
        if cmd == 43706 and len(body) > 100:
            return decode_bag(body)
    return None


def ct_list(bag, which):
    return [int(p.get("catchTime") or 0) for p in (bag.get(which) or [])]


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
    apply = "--apply" in sys.argv
    cred = json.load(open(r"E:\seer研究室\work\cred_%d_fresh.json" % uid, encoding="utf-8"))
    r, e = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
    print("refresh:", bool(r), e if not r else "")
    if not r:
        return 1
    cred["token"] = r["token"]
    cred["refresh_token"] = r.get("refresh_token") or cred["refresh_token"]
    json.dump(cred, open(r"E:\seer研究室\work\cred_%d_fresh.json" % uid, "w",
                         encoding="utf-8"), ensure_ascii=False, indent=1)
    gw = C.gateway_handshake(r["token"], uid=uid)
    cands = [(str(s[0]), int(s[1])) for s in (list(gw[1]) if gw and gw[1] else [])]
    sess = None
    for ip, port in cands[:3]:
        try:
            sess, _ = C.game_login(r["token"], (ip, port), uid=uid, timeout=10.0)
            break
        except Exception as ex:  # noqa: BLE001
            print("login fail", ip, port, repr(ex)[:60])
    if sess is None:
        return 1
    print("登录成功")
    bag = read_bag(sess)
    if not bag:
        print("背包读取失败")
        return 1
    b1 = ct_list(bag, "bag1")
    b2 = ct_list(bag, "bag2")
    print("bag1:", b1)
    print("bag2:", b2)
    if not apply:
        print("（预览，加 --apply 测试实际交换）")
        return 0
    # 测试 op=3：出战位互换（bag1[0] <-> bag1[1]）
    if len(b1) >= 2:
        body = (3).to_bytes(4, "big") + b1[0].to_bytes(4, "big") + b1[1].to_bytes(4, "big")
        print("→ op=3 交换 bag1 位置 0/1")
        C.send_cmd(sess, 41467, body)
        time.sleep(1.0)
        bag = read_bag(sess)
        print("  结果 bag1:", ct_list(bag, "bag1"))
    # 测试 op=1：出战 <-> 仓库
    if b2 and len(b1) >= 1:
        body = (1).to_bytes(4, "big") + b1[0].to_bytes(4, "big") + b2[0].to_bytes(4, "big")
        print("→ op=1 交换 bag1[0] <-> bag2[0]")
        C.send_cmd(sess, 41467, body)
        time.sleep(1.0)
        bag = read_bag(sess)
        print("  结果 bag1:", ct_list(bag, "bag1"))
        print("  结果 bag2:", ct_list(bag, "bag2"))
    # 还原：把 bag1 顺序换回原样（op=3 依次交换）—— 用当前 vs 原始对比
    cur = ct_list(bag, "bag1")
    target = b1
    if set(cur) != set(target):
        # 首次 op=1 交换还在：把原 bag1[0] 从仓库换回来
        cur2 = ct_list(bag, "bag2")
        if cur and b1 and b1[0] in cur2:
            body = (1).to_bytes(4, "big") + cur[0].to_bytes(4, "big") + b1[0].to_bytes(4, "big")
            print("→ op=1 还原 bag1[0] <-> 仓库中的原宠")
            C.send_cmd(sess, 41467, body)
            time.sleep(1.0)
            bag = read_bag(sess)
            cur = ct_list(bag, "bag1")
    if set(cur) == set(target):
        for i in range(len(target)):
            if cur[i] != target[i]:
                j = cur.index(target[i])
                body = (3).to_bytes(4, "big") + cur[i].to_bytes(4, "big") + cur[j].to_bytes(4, "big")
                C.send_cmd(sess, 41467, body)
                time.sleep(0.5)
                cur[i], cur[j] = cur[j], cur[i]
        print("还原后 bag1:", cur)
    else:
        print("⚠ 出战成员集合已改变（op=1 交换未还原），当前 bag1:", cur)
    try:
        sess.sock.close()
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
