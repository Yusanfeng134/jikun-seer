# -*- coding: utf-8 -*-
"""深挖 41635 对手资料结构：定位全部宠物记录（catchTime/species/level/技能槽）。"""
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
    s2c = bytearray()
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
            if p2 == local_port:
                s2c += data
    return bytes(s2c)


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


def u32(b, i):
    return int.from_bytes(b[i:i + 4], "big")


def main():
    path = r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    port = "5302"
    raw = load(path, port)
    init = None
    for pt in split(raw, fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()

    for pt in split(raw, key):
        cmd = int.from_bytes(pt[1:5], "big")
        if cmd != 41635:
            continue
        b = pt[13:]
        print("41635 body len=%d" % len(b))
        # 所有 catchTime 候选（含上下文）
        print("\n-- 候选 catchTime（0x40000000..0x7FFFFFFF）--")
        n = 0
        for i in range(0, len(b) - 20, 4):
            v = u32(b, i)
            if not (0x40000000 <= v <= 0x7FFFFFFF):
                continue
            ctx = [u32(b, j) for j in range(max(0, i - 4), min(len(b), i + 24), 4)]
            print("  @%5d ct=%08X ctx=%s" % (i, v, ["%08X" % x for x in ctx]))
            n += 1
            if n >= 40:
                break
        # 找战斗中对手宠物
        for target in (0x68DF7519, 0x4F79A3F7, 0x68F8ADA8, 0x5B954884):
            pos = b.find(target.to_bytes(4, "big"))
            print("  target %08X @ %s" % (target, pos))
        # 头部 u32
        print("\n-- 头部 u32[0:24] --")
        print("  ", ["%08X" % u32(b, i) for i in range(0, 96, 4)])
        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
