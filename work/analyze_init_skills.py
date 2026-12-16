# -*- coding: utf-8 -*-
"""离线校验 init 宠物技能解析：从真实客户端抓包里同时取出
  - S2C 1001 init（宠物/技能数据）
  - 同连接后续 C2S 2405（真实客户端实际使用的技能ID）
并检查技能ID是否落在解析出的技能列表里，用于验证 pets_from_init 偏移。

用法: python analyze_init_skills.py <sniff.txt> [更多sniff文件...]
"""
import hashlib
import sys

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
import flash_crypto as fc  # noqa: E402
import pets_from_init as P  # noqa: E402


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def split_stream(buf):
    frames = []
    pos = 0
    while pos + 4 <= len(buf):
        ln = int.from_bytes(buf[pos:pos + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or pos + ln > len(buf):
            break
        frames.append(buf[pos:pos + ln])
        pos += ln
    return frames


def analyze(sniff):
    print("=" * 12, sniff)
    recs = P.load(sniff)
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
        s2c = split_stream(bytes(s2c_buf))
        c2s = split_stream(bytes(c2s_buf))
        init_ib = None
        for fr in s2c:
            try:
                info = fc.unpack_frame(fr, fc.KEY)
            except Exception:  # noqa: BLE001
                continue
            if info["ver"] == 0x3E and info["cmd"] == 1001 and len(info["body"]) > 1000:
                init_ib = info["body"]
                break
        if init_ib is None:
            continue
        uid = int.from_bytes(init_ib[0:4], "big")
        seed = int.from_bytes(init_ib[-4:], "big")
        key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
        print("conn %s:%d -> %s:%d init=%d uid=%d key=%s"
              % (ck[0][0], ck[0][1], ck[1][0], ck[1][1], len(init_ib), uid, key.decode()))
        # 解析宠物技能
        try:
            end, pets = P.parse_pet_segments(init_ib)
        except Exception as e:  # noqa: BLE001
            print("  parse error", repr(e)[:100])
            continue
        parsed = set()
        for p in pets:
            print("  ct=%08X sp=%-5d skills=%s"
                  % (p["catchTime"], p["id"], ["%04X" % s for s in p["skills"]]))
            parsed.update(s for s in p["skills"] if s)
        # 真实客户端 2405
        real = []
        for fr in c2s:
            try:
                info = fc.unpack_frame(fr, key)
            except Exception:  # noqa: BLE001
                continue
            if info["cmd"] == 2405 and len(info["body"]) >= 4:
                real.append(int.from_bytes(info["body"][0:4], "big"))
        real_u = list(dict.fromkeys(real))
        print("  真实 2405 技能: %s" % ["%04X" % s for s in real_u[:20]])
        if real_u:
            hit = [s for s in real_u if s in parsed]
            miss = [s for s in real_u if s not in parsed]
            print("  在解析技能中: %d/%d, 未中: %s"
                  % (len(hit), len(real_u), ["%04X" % s for s in miss]))
            for s in miss[:6]:
                idx = [i for i in range(len(init_ib) - 3)
                       if int.from_bytes(init_ib[i:i + 4], "big") == s]
                print("    技能 %04X 在 init 偏移: %s" % (s, idx[:6]))


def main():
    for path in sys.argv[1:]:
        try:
            analyze(path)
        except Exception as e:  # noqa: BLE001
            print("ERR", path, repr(e)[:120])


if __name__ == "__main__":
    main()
