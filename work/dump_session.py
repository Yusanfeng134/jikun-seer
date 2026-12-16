# -*- coding: utf-8 -*-
"""用正确密钥解码真实客户端完整会话，按时间顺序列出 C2S/S2C TMF 帧（含 body）。"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
from flash_crypto import m_decrypt  # noqa: E402

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def load(path):
    recs = []
    for ln in open(path, encoding="utf-8", errors="ignore"):
        m = PAT.search(ln)
        if not m:
            continue
        t, d, sip, sp, dip, dp, n, hx = m.groups()
        if not hx:
            continue
        try:
            data = bytes.fromhex(hx)
        except ValueError:
            continue
        recs.append((t, d, sip, int(sp), dip, int(dp), data))
    return recs


def split_frames(b):
    if b.startswith(b"<policy-file-request/>"):
        b = b[23:]
    fr = []
    pos = 0
    ci = 0
    while pos + 4 <= len(b):
        L = int.from_bytes(b[pos:pos + 4], "big")
        if not (5 <= L <= 300000) or pos + L > len(b):
            break
        fr.append((pos, b[pos + 4:pos + L]))
        pos += L
        ci += 1
    return fr


def main(path, srv_filter=None, maxframes=400):
    recs = load(path)
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    for ck, rs in conns.items():
        (sip, sp), (dip, dp) = ck
        # 服务器端 = 端口在 1200-3400 或 1863 的一侧
        if 1200 <= dp <= 3400:
            server = "%s:%d" % (sip, sp)  # 反向
        else:
            server = "%s:%d" % (dip, dp)
        if srv_filter and server != srv_filter:
            continue
        c2s_buf = bytearray()
        s2c_buf = bytearray()
        for r in rs:
            if r[1] == "C2S":
                c2s_buf += r[6]
            else:
                s2c_buf += r[6]
        c2s = split_frames(bytes(c2s_buf))
        s2c = split_frames(bytes(s2c_buf))
        # 默认密钥解 1001
        login = None
        for off, fr in c2s:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login = (off, fr, pt)
                break
        if not login:
            continue
        init = None
        init_off = None
        for off, fr in s2c:
            try:
                pt = m_decrypt(fr)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001:
                init = pt
                init_off = off
                break
        if not init:
            continue
        body = init[13:]
        seed = int.from_bytes(body[-4:], "big")
        uid = int.from_bytes(body[0:4], "big")
        key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
        result_seed = int.from_bytes(init[9:13], "big")
        print("=" * 120)
        print("%s  server=%s" % (path, server))
        print("uid=%d seed=0x%08X KEY=%r 1001_result=0x%08X  init_body=%d"
              % (uid, seed, key, result_seed, len(body)))
        print("login_off=%s init_off=%s  c2s_frames=%d s2c_frames=%d"
              % (login[0], init_off, len(c2s), len(s2c)))
        # 按全局顺序打印（用原始记录顺序近似：合并方向顺序会丢，这里用 4 字节偏移排序不可靠；
        # 改为分别按 buffer 偏移打印）
        def show(frames, direction, lim):
            n = 0
            bad = 0
            for off, fr in frames:
                pt = m_decrypt(fr, key)
                tmf = len(pt) >= 13 and pt[0] in (0x31, 0x3E)
                if not tmf:
                    # 试默认密钥（密钥切换前的帧）
                    try:
                        pt = m_decrypt(fr)
                        tmf = len(pt) >= 13 and pt[0] in (0x31, 0x3E)
                    except Exception:
                        tmf = False
                if not tmf:
                    bad += 1
                    continue
                n += 1
                if n <= lim:
                    cmd = int.from_bytes(pt[1:5], "big")
                    u = int.from_bytes(pt[5:9], "big")
                    res = int.from_bytes(pt[9:13], "big")
                    bd = pt[13:]
                    print("  %s #%-3d off=%-7d len=%-5d cmd=%-6d uid=%-10d result=0x%08X body(%d)=%s"
                          % (direction, n, off, len(fr) + 4, cmd, u, res, len(bd), bd[:80].hex()))
            print("  %s total_ok=%d bad=%d" % (direction, n, bad))
        show(c2s, "C2S", 80)
        show(s2c, "S2C", 60)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\capture_real_login\sniff_20261122_162953.txt"
    srv = sys.argv[2] if len(sys.argv) > 2 else None
    main(path, srv)
