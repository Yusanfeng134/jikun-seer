# -*- coding: utf-8 -*-
"""快速探测账号能否进巅峰（最多试 4 个服务器，每个用新 token）。

用法: python quick_peak_probe.py <uid>
输出每个服务器的 init/宠物数/45137 回执。
"""
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402
from flash_bot import WARMUP, SERVER  # noqa: E402

UID = int(sys.argv[1]) if len(sys.argv) > 1 else 926097051
CRED = r"E:\seer研究室\work\cred_%d_fresh.json" % UID
MAX_SERVERS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
FIELD = int(sys.argv[3]) if len(sys.argv) > 3 else 1


def fresh_token():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh fail: %s" % err)
    cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
    cred["token"] = res["token"]
    cred["token_ts"] = time.time()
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
                import flash_crypto as fc
                info = fc.unpack_frame(buf[i:i + ln], sess.key)
            except Exception:
                i += ln
                continue
            i += ln
            out.append((info["cmd"], info.get("body") or b""))
        buf = buf[i:] if i else buf
    return out, buf, False


def main():
    tok = fresh_token()
    try:
        _gw = C.gateway_handshake(tok, uid=UID)
        servers = list(_gw[1]) if _gw and _gw[1] else []
    except Exception as e:
        print("网关失败:", repr(e)[:80])
        return 1
    h, pp = SERVER.rsplit(":", 1)
    servers = servers + [(h, int(pp))]
    seen, cands = set(), []
    for ip, port in servers:
        if (ip, int(port)) not in seen:
            seen.add((ip, int(port)))
            cands.append((ip, int(port)))
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
    for ip, port in cands[:MAX_SERVERS]:
        try:
            t = fresh_token()
            sess, _ = C.game_login(t, (ip, port), uid=UID, timeout=12.0)
        except Exception as e:
            print("%s:%d 登录失败 %s" % (ip, port, repr(e)[:50]), flush=True)
            continue
        try:
            _e, pets = parse_pet_segments(sess.init_body)
        except Exception:
            pets = []
        if len(pets) < 5:
            print("%s:%d init=%d pets=%d（数据不完整，跳过）"
                  % (ip, port, len(sess.init_body), len(pets)), flush=True)
            try:
                sess.sock.close()
            except OSError:
                pass
            continue
        buf = b""
        for f in tpl["frames"][:8]:
            C.send_cmd(sess, int(f["cmd"]), bytes.fromhex(f["body_hex"]))
            time.sleep(0.03)
        time.sleep(0.3)
        C.send_cmd(sess, 43706)
        pump(sess, buf, 3.0)
        for c, b in WARMUP:
            C.send_cmd(sess, c, b)
            time.sleep(0.1)
        pump(sess, buf, 1.2)
        # 面板预热（真实客户端 45137 前必发；缺失会导致 45139 被拒）
        try:
            _ph = json.load(open(r"E:\seer研究室\work\peak_preheat.json", encoding="utf-8"))
            for _c, _hx in _ph:
                C.send_cmd(sess, int(_c), bytes.fromhex(_hx or ""))
                time.sleep(0.03)
            pump(sess, buf, 0.3)
        except Exception:
            pass
        C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + FIELD.to_bytes(4, "big"))
        a37 = None
        end = time.time() + 10
        while time.time() < end:
            fr, buf, closed = pump(sess, buf, 0.4)
            for c, b in fr:
                if c == 45137:
                    a37 = b
            if a37 is not None or closed:
                break
        try:
            sess.sock.close()
        except OSError:
            pass
        if a37 is not None and len(a37) == 4:
            print("%s:%d init=%d pets=%d → ✅ 45137 接受，可进巅峰"
                  % (ip, port, len(sess.init_body), len(pets)), flush=True)
            return 0
        print("%s:%d init=%d pets=%d → 45137 被拒/无回执（%s）"
              % (ip, port, len(sess.init_body), len(pets),
                 a37.hex() if a37 is not None else "NONE"), flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
