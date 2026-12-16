# -*- coding: utf-8 -*-
"""解码 capture_6v6_flash 抓包格式（WinDivert，中文方向标记）。

用法: python decode_6v6flash.py
"""
import hashlib
import re
import sys
from collections import Counter

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

PATH = r"C:\pktcap\capture_6v6_flash\game_20261120_220816.txt"
RX = re.compile(
    r"\[(\d\d:\d\d:\d\d)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*字节\s*\|\s*([0-9a-fA-F]*)")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def frames(buf):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (17 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        out.append(bytes(buf[i:i + ln]))
        i += ln
    return out


def main():
    local = {}
    with open(PATH, "rb") as f:
        for raw in f:
            try:
                line = raw.decode("utf-8", "replace")
            except Exception:
                continue
            m = RX.search(line)
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            key = (ip1, p1, ip2, p2)
            local.setdefault(key, {"ts": ts, "buf": bytearray()})["buf"] += data

    # 找游戏连接（双方都非 443、非本地回环）
    cands = []
    for k, v in local.items():
        ip1, p1, ip2, p2 = k
        if "443" in (p1, p2) or "10146" in (p1, p2):
            continue
        if ip1 in ("192.168.1.3",) or ip2 in ("192.168.1.3",):
            cands.append(k)
    print("candidate conns:", cands)

    for k in cands:
        ip1, p1, ip2, p2 = k
        # 两个方向
        directions = {}
        for kk, v in local.items():
            if kk[0] == ip1 and kk[1] == p1 and kk[2] == ip2 and kk[3] == p2:
                directions["fwd"] = v
            if kk[0] == ip2 and kk[1] == p2 and kk[2] == ip1 and kk[3] == p1:
                directions["rev"] = v
        fwd = directions.get("fwd", {}).get("buf", bytearray())
        rev = directions.get("rev", {}).get("buf", bytearray())

        def find_login(buf):
            for fr in frames(buf):
                try:
                    info = fc.unpack_frame(fr, fc.KEY)
                except Exception:
                    continue
                if info.get("cmd") == 1001 and len(info.get("body") or b"") > 60:
                    return info["body"]
            return None

        lb = find_login(fwd)
        if not lb:
            lb = find_login(rev)
        if not lb:
            continue
        print("=" * 70)
        print("game conn", k, "fwd", len(fwd), "rev", len(rev))
        print("login body len", len(lb), lb.hex())
        # 找 init
        init = None
        direction = "rev"
        for fr in frames(rev):
            try:
                info = fc.unpack_frame(fr, fc.KEY)
            except Exception:
                continue
            if info.get("cmd") == 1001 and len(info.get("body") or b"") > 1000:
                init = info
                break
        if not init:
            for fr in frames(fwd):
                try:
                    info = fc.unpack_frame(fr, fc.KEY)
                except Exception:
                    continue
                if info.get("cmd") == 1001 and len(info.get("body") or b"") > 1000:
                    init = info
                    direction = "fwd"
                    break
        if not init:
            print("no init found")
            continue
        ib = init["body"]
        uid = int.from_bytes(ib[:4], "big")
        seed = int.from_bytes(ib[-4:], "big")
        skey = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
        print("init len", len(ib), "uid", uid, "key", skey)
        # 解全部帧统计 cmd
        c2s_cmds = Counter()
        for fr in frames(fwd):
            try:
                info = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            c2s_cmds[info.get("cmd")] += 1
        s2c_cmds = Counter()
        for fr in frames(rev):
            try:
                info = fc.unpack_frame(fr, skey)
            except Exception:
                continue
            s2c_cmds[info.get("cmd")] += 1
        print("c2s cmds:", c2s_cmds.most_common(25))
        print("s2c cmds:", s2c_cmds.most_common(15))
        peak = [c for c in list(c2s_cmds) if 45000 <= c <= 46000]
        print("c2s 45xxx:", sorted(peak))
        return 0
    print("no game conn decoded")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
