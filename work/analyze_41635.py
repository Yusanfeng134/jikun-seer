# -*- coding: utf-8 -*-
"""分析真实 3v3 抓包中的 41635（对手资料）结构，定位宠物 species 字段。

输出：41635 body 长度、u32 列表，以及 BP stage1/45143 中出现的对手 catchTime 在 41635 中的位置与上下文。
"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

RX = re.compile(
    r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*(?:字节)?\s*\|\s*([0-9a-fA-F]*)")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def load(path, local_port):
    c2s, s2c = bytearray(), bytearray()
    with open(path, "rb") as f:
        for raw in f:
            m = RX.search(raw.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            if p1 == local_port:
                c2s += data
            if p2 == local_port:
                s2c += data
    return bytes(c2s), bytes(s2c)


def split(buf, key):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        try:
            pt = fc.m_decrypt(buf[i + 4:i + ln], key)
        except Exception:
            break
        out.append(pt)
        i += ln
    return out


def main():
    path = r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    port = "5302"
    c2s_raw, s2c_raw = load(path, port)
    init = None
    for pt in split(s2c_raw, fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("no init"); return 1
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    frames = split(s2c_raw, key) + split(c2s_raw, key)
    c2s = split(c2s_raw, key)

    # 找 BP stage1（C2S 45144 body 含对手 catchTime 列表）
    stage1 = None
    for pt in c2s:
        cmd = int.from_bytes(pt[1:5], "big")
        b = pt[13:]
        if cmd == 45144 and len(b) >= 32:
            u = [int.from_bytes(b[i:i + 4], "big") for i in range(0, 32, 4)]
            if u[0] == 1:
                stage1 = u
                break
    print("BP stage1:", ["%08X" % x for x in (stage1 or [])])
    opp_cts = [x for x in (stage1 or [])[3:] if 0x40000000 <= x <= 0x7FFFFFFF]

    for pt in split(s2c_raw, key):
        cmd = int.from_bytes(pt[1:5], "big")
        if cmd != 41635:
            continue
        b = pt[13:]
        print("\n41635 len=%d" % len(b))
        u = [int.from_bytes(b[i:i + 4], "big") for i in range(0, min(len(b), 160), 4)]
        print("u32[0:40]:", ["%08X" % x for x in u])
        for ct in opp_cts:
            pos = b.find(ct.to_bytes(4, "big"))
            if pos < 0:
                print("  opp ct %08X: not found" % ct)
                continue
            s = max(0, pos - 24)
            ctx = [int.from_bytes(b[j:j + 4], "big") for j in range(s, min(len(b), pos + 24), 4)]
            print("  opp ct %08X @%d ctx: %s" % (ct, pos, ["%08X" % x for x in ctx]))
        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
