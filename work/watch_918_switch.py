# -*- coding: utf-8 -*-
"""918 换宠验证：每 5 分钟轻量探测一次 45137，一旦解禁立刻完整跑一局 3v3。

探测：刷新 token → 登录主服 → 预热 → 45137（只探测，不发匹配/不进战斗）。
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402
from flash_bot import WARMUP  # noqa: E402

UID = 918384667
CRED = r"E:\seer研究室\work\cred_918384667_fresh.json"
LOG = r"E:\seer研究室\work\watch_918_switch.log"
PY = r"C:\py312\python.exe"
BOT = r"E:\seer研究室\work\flash_bot.py"
SERVERS = [("101.35.207.167", 1285), ("124.220.171.66", 1218), ("101.35.207.167", 1284)]
DEADLINE = time.mktime(time.strptime("2026-11-27 23:59:00", "%Y-%m-%d %H:%M:%S"))


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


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
                info = fc.unpack_frame(buf[i:i + ln], sess.key)
            except Exception:
                i += ln
                continue
            i += ln
            out.append((info["cmd"], info.get("body") or b""))
        buf = buf[i:] if i else buf
    return out, buf, False


def probe():
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json", encoding="utf-8"))
    for ip, port in SERVERS:
        try:
            tok = fresh_token()
            sess, _ = C.game_login(tok, (ip, int(port)), uid=UID, timeout=12.0)
        except Exception as e:                   # noqa: BLE001
            log("  %s:%d 登录失败 %r" % (ip, port, str(e)[:50]))
            continue
        try:
            _e, pets = parse_pet_segments(sess.init_body)
        except Exception:
            pets = []
        if len(pets) < 5:
            log("  %s:%d 数据不完整（pets=%d）" % (ip, port, len(pets)))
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
        pump(sess, buf, 2.5)
        for c, b in WARMUP:
            C.send_cmd(sess, c, b)
            time.sleep(0.1)
        pump(sess, buf, 1.0)
        C.send_cmd(sess, 45137, (1).to_bytes(4, "big") + (1).to_bytes(4, "big"))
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
            log("  %s:%d 45137 接受 ✅（解禁）" % (ip, port))
            return True
        log("  %s:%d 45137 被拒（%s）" % (ip, port, a37.hex() if a37 is not None else "NONE"))
    return False


def run_battle():
    env = dict(os.environ)
    for k in ("FLASH_SERVER", "FLASH_DRY", "FLASH_CHECK_UNBAN", "FLASH_MATCH_PROBE"):
        env.pop(k, None)
    env.update({
        "FLASH_TRIES": "1",
        "FLASH_ROUNDS": "1",
        "FLASH_SERVER": "101.35.207.167:1285",
        "PEAK_MAX_PER_HOUR": "10",
        "PEAK_MIN_GAP": "30",
        "MATCH_TOTAL_SEC": "150",
        "RESTART_TRIES": "1",
        "SURRENDER_AFTER_ROUNDS": "25",
        "FLASH_DEBUG_BATTLE": "1",
    })
    out = r"E:\seer研究室\work\test_918_switch_live.txt"
    with open(out, "w", encoding="utf-8") as fh:
        rc = subprocess.run([PY, "-X", "utf8", BOT, str(UID), "1", "1", "300"],
                            stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    log("完整对局结束 exit=%d（%s）" % (rc, out))
    return rc


def main():
    log("=== 918 换宠验证看护启动（每 5 分钟探测，截止 23:59） ===")
    while time.time() < DEADLINE:
        try:
            if probe():
                log("检测到解禁 → 立即完整跑一局")
                run_battle()
                return 0
        except Exception as e:                   # noqa: BLE001
            log("探测异常: %r" % (str(e)[:80],))
        time.sleep(300)
    log("=== 截止时间到，停止 ===")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
