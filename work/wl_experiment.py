# -*- coding: utf-8 -*-
"""增量测试"世界数据加载"命令组合对 45137 响应延迟/会话存活的影响。

用法: python wl_experiment.py
"""
import json
import sys
import time
import socket

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import tmf_client as C      # noqa: E402
import flash_crypto as fc   # noqa: E402

UID = 916411792
CRED = r"E:\seer研究室\work\cred_small_fresh.json"
SERVER = ("124.220.171.66", 1248)

PETS = [0x62BF0130, 0x633F9269, 0x633F9261, 0x62C2418F,
        0x62C2418D, 0x62C24188, 0x62C2418B]


def frame(cmd, body=b""):
    return (cmd, body)


SETS = {
    "S0 无世界加载": [],
    "S1 +2303": [frame(2303, bytes.fromhex("00000000000003e8"))],
    "S2 +4047": [frame(2303, bytes.fromhex("00000000000003e8")),
                 frame(4047)],
    "S3 +4475": [frame(2303, bytes.fromhex("00000000000003e8")),
                 frame(4047),
                 frame(4475, bytes.fromhex("00061ae500061d0a00000002"))],
    "S4 +42399": [frame(2303, bytes.fromhex("00000000000003e8")),
                  frame(4047),
                  frame(4475, bytes.fromhex("00061ae500061d0a00000002")),
                  frame(42399, bytes.fromhex(
                      "00000019001a0df7001a488a001a52bb00155e20001a0baf"))],
    "S5 +2301x7": [frame(2303, bytes.fromhex("00000000000003e8"))] +
                  [frame(2301, p.to_bytes(4, "big")) for p in PETS],
    "S6 +46046": [frame(2303, bytes.fromhex("00000000000003e8")),
                  frame(4047),
                  frame(46046, bytes.fromhex(
                      "000000120001e77f000040f1000040f200000cea00000ceb"))],
}

def _tpl_frames():
    tpl = json.load(open(r"E:\seer研究室\work\replay_template.json",
                         encoding="utf-8"))
    out = []
    for f in tpl["frames"][:8]:
        out.append((int(f["cmd"]), bytes.fromhex(f["body_hex"])))
    return out


def _tpl_sanitized():
    out = []
    for cmd, body in _tpl_frames():
        if cmd in (2051, 2052):
            body = (0x369F5590).to_bytes(4, "big")
        out.append((cmd, body))
    return out


def _tpl_no_player():
    return [(c, b) for c, b in _tpl_frames() if c not in (2051, 2052)]


SETS["T1 模板8帧(原样)"] = _tpl_frames()
SETS["T2 模板:2051/2052换本号"] = _tpl_sanitized()
SETS["T3 模板去掉2051/2052"] = _tpl_no_player()


def login():
    cred = json.load(open(CRED, encoding="utf-8"))
    res, err = C.refresh_token(str(UID), cred["refresh_token"],
                               cred["duid"], "20210906002")
    if not res:
        raise RuntimeError("refresh failed: %s" % err)
    try:
        cred["refresh_token"] = res.get("refresh_token") or cred["refresh_token"]
        json.dump(cred, open(CRED, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except OSError:
        pass
    tok = res["token"]
    C.gateway_handshake(tok, uid=UID)
    sess, _ = C.game_login(tok, SERVER, timeout=20.0, uid=UID)
    return sess


def drain(sess, sec):
    """读取若干秒，返回 (bytes, closed_flag, list_of_cmd)"""
    t = time.time()
    sess.sock.settimeout(0.25)
    data = b""
    cmds = []
    closed = False
    while time.time() - t < sec:
        try:
            d = sess.sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            closed = True
            break
        if not d:
            closed = True
            break
        data += d
        # 逐帧解析（可能跨包）
        i = 0
        while i + 4 <= len(data):
            ln = int.from_bytes(data[i:i + 4], "big")
            if ln < 17 or i + ln > len(data):
                break
            try:
                info = fc.unpack_frame(data[i:i + ln], sess.key)
            except Exception:
                i += ln
                continue
            i += ln
            cmds.append(info.get("cmd"))
        data = data[i:] if i else data
    return data, closed, cmds


def run_case(name, frames):
    try:
        sess = login()
    except Exception as e:
        print("%-14s login失败: %r" % (name, e))
        return
    drain(sess, 1.2)
    closed = False
    for cmd, body in frames:
        try:
            C.send_cmd(sess, cmd, body)
        except Exception as e:
            print("%-14s 发送 %d 失败: %r" % (name, cmd, str(e)[:60]))
            closed = True
            break
        time.sleep(0.15)
        _, c2, _ = drain(sess, 0.35)
        if c2:
            print("%-14s 发 %d 后连接被关闭" % (name, cmd))
            closed = True
            break
    if closed:
        try:
            sess.sock.close()
        except OSError:
            pass
        return
    drain(sess, 0.5)
    # 测 45137 延迟
    t0 = time.time()
    C.send_cmd(sess, 45137, bytes.fromhex("0000000100000001"))
    lat = None
    data = b""
    closed = False
    end = time.time() + 45
    sess.sock.settimeout(0.25)
    while time.time() < end:
        try:
            d = sess.sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            closed = True
            break
        if not d:
            closed = True
            break
        data += d
        i = 0
        while i + 4 <= len(data):
            ln = int.from_bytes(data[i:i + 4], "big")
            if ln < 17 or i + ln > len(data):
                break
            try:
                info = fc.unpack_frame(data[i:i + ln], sess.key)
            except Exception:
                i += ln
                continue
            i += ln
            if info.get("cmd") == 45137:
                lat = time.time() - t0
                break
        data = data[i:] if i else data
        if lat:
            break
    print("%-14s 45137 ack=%s closed=%s" % (
        name, ("%.2fs" % lat) if lat else "timeout45", closed))
    try:
        sess.sock.close()
    except OSError:
        pass


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    for name, frames in SETS.items():
        if only and only not in name:
            continue
        run_case(name, frames)
        time.sleep(1.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
