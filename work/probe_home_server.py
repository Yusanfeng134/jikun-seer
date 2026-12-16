# -*- coding: utf-8 -*-
"""多次网关握手收集服务器并集，再逐个探测 45137 是否接受（找账号主服）。

用法：python probe_home_server.py <uid> [max_probe]
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import tmf_client as C  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

WORK = r"E:\seer研究室\work"


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 916411792
    max_probe = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    cred = json.load(open("%s\\cred_%d_fresh.json" % (WORK, uid), encoding="utf-8"))

    def fresh():
        r, e = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
        if not r:
            raise RuntimeError("refresh fail: %s" % e)
        if r.get("refresh_token"):
            cred["refresh_token"] = r["refresh_token"]
        json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                             encoding="utf-8"), ensure_ascii=False, indent=1)
        return r["token"]

    union = []
    seen = set()
    for k in range(4):
        tok = fresh()
        try:
            gw = C.gateway_handshake(tok, uid=uid)
            servers = list(gw[1]) if gw and gw[1] else []
        except Exception as e:  # noqa: BLE001
            print("网关握手失败(%d): %r" % (k, str(e)[:60]))
            continue
        new = 0
        for s in servers:
            key = (str(s[0]), int(s[1]))
            if key not in seen:
                seen.add(key)
                union.append(key)
                new += 1
        print("第 %d 次网关: %d 个服务器（新增 %d，累计 %d）"
              % (k + 1, len(servers), new, len(union)))
        time.sleep(1.0)
    print("服务器并集(%d): %s" % (len(union), union))

    # 逐个探测：登录 + 45137
    tpl = json.load(open(WORK + r"\replay_template.json", encoding="utf-8"))
    try:
        from flash_bot import WARMUP
    except Exception:  # noqa: BLE001
        WARMUP = []
    for ip, port in union[:max_probe]:
        try:
            tok = fresh()
            sess, _ = C.game_login(tok, (ip, port), uid=uid, timeout=12.0)
        except Exception as e:  # noqa: BLE001
            print("  %s:%s 登录失败 %r" % (ip, port, str(e)[:50]))
            continue
        try:
            _e, pets = parse_pet_segments(sess.init_body)
        except Exception:  # noqa: BLE001
            pets = []
        if len(pets) < 5:
            print("  %s:%s 数据不完整 pets=%d" % (ip, port, len(pets)))
            try:
                sess.sock.close()
            except OSError:
                pass
            continue
        for f in tpl["frames"][:8]:
            C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
            time.sleep(0.03)
        time.sleep(0.3)
        C.send_cmd(sess, 43706)
        time.sleep(1.0)
        for c, b in WARMUP:
            C.send_cmd(sess, c, b)
            time.sleep(0.1)
        time.sleep(0.8)
        C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
        a37 = None
        end = time.time() + 8
        sess.sock.settimeout(0.2)
        buf = b""
        while time.time() < end:
            try:
                d = sess.sock.recv(65536)
            except Exception:  # noqa: BLE001
                continue
            if not d:
                break
            buf += d
            import flash_crypto as fc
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
                if info.get("cmd") == 45137:
                    a37 = info.get("body") or b""
            buf = buf[i:]
            if a37 is not None:
                break
        try:
            sess.sock.close()
        except OSError:
            pass
        if a37 is not None and len(a37) == 4:
            print("  %s:%s init=%d pets=%d → ✅ 45137 接受！" % (ip, port, len(sess.init_body), len(pets)))
            return 0
        print("  %s:%s init=%d pets=%d → 被拒（%s）"
              % (ip, port, len(sess.init_body), len(pets), a37.hex() if a37 else "NONE"))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
