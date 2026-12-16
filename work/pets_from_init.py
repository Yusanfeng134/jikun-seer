# -*- coding: utf-8 -*-
"""从 TMF 1001 init body 解析宠物列表（catchTime / 技能 / 属性），并可选对照抓包 BP 数据。

用法：
  python pets_from_init.py <sniff.txt> [--bp-cmds 45144,41635]
"""
from __future__ import annotations

import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\semantics")
sys.path.insert(0, r"E:\seer研究室\work\init_verify")
import flash_crypto  # noqa: E402
try:  # 布局模拟模块只在个别调试函数里用到，缺失不应影响客户端启动
    import position_sim  # noqa: E402
except Exception:  # noqa: BLE001
    position_sim = None

PAT = re.compile(r"\[([\d:.]+)\] (C2S|S2C) ([\d.]+):(\d+) -> ([\d.]+):(\d+) \| (\d+) \| ([0-9a-f]*)")
DEFAULT = flash_crypto.KEY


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
    while pos + 4 <= len(b):
        L = int.from_bytes(b[pos:pos + 4], "big")
        if not (5 <= L <= 8 * 1024 * 1024) or pos + L > len(b):
            break
        fr.append(b[pos + 4:pos + L])
        pos += L
    return fr


def find_init(sniff):
    recs = load(sniff)
    conns = {}
    for r in recs:
        a = (r[2], r[3])
        b = (r[4], r[5])
        k = (a, b) if a < b else (b, a)
        conns.setdefault(k, []).append(r)
    for ck, rs in conns.items():
        c2s_buf = bytearray()
        s2c_buf = bytearray()
        for r in rs:
            if r[1] == "C2S":
                c2s_buf += r[6]
            else:
                s2c_buf += r[6]
        c2s = split_frames(bytes(c2s_buf))
        s2c = split_frames(bytes(s2c_buf))
        login = None
        for fr in c2s:
            try:
                pt = flash_crypto.m_decrypt(fr, DEFAULT)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x31 and int.from_bytes(pt[1:5], "big") == 1001:
                login = pt
                break
        if not login:
            continue
        for fr in s2c:
            try:
                pt = flash_crypto.m_decrypt(fr, DEFAULT)
            except Exception:
                continue
            if len(pt) >= 13 and pt[0] == 0x3E and int.from_bytes(pt[1:5], "big") == 1001 and len(pt) > 1000:
                return pt[13:], ck, rs
    return None, None, None


def parse_pet_segments(body):
    """用 position_sim 的字段顺序跑一遍，拦截 pet_info 记录每只宠物的段范围。"""
    segs = []
    if position_sim is None:
        raise RuntimeError("position_sim 未安装（仅调试功能）")
    orig = position_sim.pet_info

    def wrapper(r):
        start = r.pos
        orig(r)
        segs.append((start, r.pos))

    position_sim.pet_info = wrapper
    try:
        r = position_sim.simulate(body)
    finally:
        position_sim.pet_info = orig
    pets = []
    for start, end in segs:
        seg = body[start:end]
        p = {
            "start": start,
            "len": end - start,
            "id": int.from_bytes(seg[0:4], "big"),
            "name": seg[4:20].split(b"\x00")[0].decode("utf-8", "replace"),
            "generation": int.from_bytes(seg[20:24], "big"),
            "level": int.from_bytes(seg[36:40], "big"),
            "catchTime": int.from_bytes(seg[148:152], "big"),
            "skills": [int.from_bytes(seg[108 + i * 8:112 + i * 8], "big") for i in range(5)],
            "skill_levels": [int.from_bytes(seg[112 + i * 8:116 + i * 8], "big") for i in range(5)],
        }
        pets.append(p)
    return r.pos, pets


def main():
    sniff = sys.argv[1]
    body, ck, rs = find_init(sniff)
    if body is None:
        print("no init found")
        return 1
    end, pets = parse_pet_segments(body)
    print("init body=%d end=%d remain=%d" % (len(body), end, len(body) - end))
    print("pets=%d" % len(pets))
    for i, p in enumerate(pets):
        print("  #%-2d catch=0x%08X id=%-6d gen=%-2d name=%-10s skills=%s levels=%s"
              % (i, p["catchTime"], p["id"], p["generation"], p["name"],
                 [hex(s) for s in p["skills"]], p["skill_levels"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
