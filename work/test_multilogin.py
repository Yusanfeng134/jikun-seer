# -*- coding: utf-8 -*-
"""测试：同一账号能否在两个不同游戏服同时保持会话（多登录）。
只读：登录后仅接收，不发送任何游戏操作帧。"""
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto  # noqa: E402
import tmf_client as C  # noqa: E402

RT = "7b6ba78b707d4a1191640eb130e3e933"
DUID = "CXMzePfDZBktReYzFxdHK13X3nSmMWiV"
UID = 919067599


def refresh():
    res, err = C.refresh_token(str(UID), RT, DUID, "20210906002")
    if not res:
        raise RuntimeError(err)
    return res["token"]


def main():
    gw, servers = C.gateway_handshake(refresh())
    print("servers:", servers[:8])
    sessions = []
    for i, server in enumerate(servers[:4]):
        try:
            sess, _ = C.game_login(refresh(), server)
        except Exception as e:
            print("login", server, "failed:", e)
            continue
        print("login", server, "OK key=", sess.key, "init_body=", len(sess.init_body))
        sessions.append((server, sess))
        if len(sessions) == 2:
            break
        time.sleep(0.3)
    if len(sessions) < 2:
        print("无法建立两个会话")
        return 1
    # 同时接收 12 秒
    print("保持 12s，观察是否被踢...")
    counts = []
    for server, sess in sessions:
        sess.sock.settimeout(0.3)
    t_end = time.time() + 12
    cnt = [0, 0]
    closed = [False, False]
    while time.time() < t_end:
        for idx, (server, sess) in enumerate(sessions):
            if closed[idx]:
                continue
            try:
                chunk = sess.sock.recv(65536)
            except Exception:
                continue
            if not chunk:
                closed[idx] = True
                print("session", idx, server, "closed at", round(12 - (t_end - time.time()), 1))
                continue
            try:
                info = flash_crypto.unpack_frame(chunk[:int.from_bytes(chunk[:4], "big")], sess.key)
                cnt[idx] += 1
            except Exception:
                pass
    for idx, (server, sess) in enumerate(sessions):
        print("session", idx, server, "frames≈", cnt[idx], "closed=", closed[idx])
    for _, sess in sessions:
        try:
            sess.sock.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
