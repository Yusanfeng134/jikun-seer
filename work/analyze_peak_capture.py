# -*- coding: utf-8 -*-
"""解析官方客户端抓包：解出 TMF 会话，打印登录后所有 C2S/S2C 命令序列，
重点输出 45137 及其前面的面板帧（用于修正客户端进巅峰前的交互）。

用法: python analyze_peak_capture.py <sniff.txt>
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


def main():
    sniff = sys.argv[1]
    recs = P.load(sniff)
    print("抓包记录 %d 条" % len(recs))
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
        c2s = split_stream(bytes(c2s_buf))
        s2c = split_stream(bytes(s2c_buf))
        if not c2s and not s2c:
            continue
        # 找 init
        uid = None
        key = None
        init_idx = None
        for i, fr in enumerate(s2c):
            try:
                info = fc.unpack_frame(fr, fc.KEY)
            except Exception:  # noqa: BLE001
                continue
            if info["ver"] == 0x3E and info["cmd"] == 1001 and len(info["body"]) > 1000:
                ib = info["body"]
                uid = int.from_bytes(ib[0:4], "big")
                seed = int.from_bytes(ib[-4:], "big")
                key = hashlib.md5(
                    str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
                init_idx = i
                break
        if key is None:
            print("conn %s:%d -> %s:%d 无 init（可能非游戏连接）"
                  % (ck[0][0], ck[0][1], ck[1][0], ck[1][1]))
            continue
        print("=" * 20)
        print("conn %s:%d -> %s:%d uid=%d key=%s init_s2c_idx=%d"
              % (ck[0][0], ck[0][1], ck[1][0], ck[1][1], uid, key.decode(), init_idx))
        events = []
        for fr in s2c[init_idx + 1:]:
            try:
                info = fc.unpack_frame(fr, key)
            except Exception:  # noqa: BLE001
                continue
            events.append(("S2C", info["cmd"], info["body"]))
        for fr in c2s:
            try:
                info = fc.unpack_frame(fr, key)
            except Exception:  # noqa: BLE001
                continue
            events.append(("C2S", info["cmd"], info["body"]))
        # 打印命令序列（合并显示，C2S 优先按抓包顺序无法精确交织，这里分别输出）
        s2c_cmds = [(c, len(b)) for _d, c, b in events if _d == "S2C"]
        c2s_cmds = [(c, len(b)) for _d, c, b in events if _d == "C2S"]
        print("S2C 序列: %s" % s2c_cmds[:40])
        print("C2S 序列: %s" % c2s_cmds[:40])
        # 45137 详情
        for _d, c, b in events:
            if c == 45137:
                print("  %s 45137 body=%s" % (_d, b.hex()[:120]))
            if c == 45139:
                print("  %s 45139 body=%s" % (_d, b.hex()[:120]))
            if c == 45144:
                print("  %s 45144 body=%s" % (_d, b.hex()[:160]))
        # 45137 前 20 个 C2S
        idx = None
        for i, (_d, c, _b) in enumerate(events):
            if _d == "C2S" and c == 45137:
                idx = i
                break
        if idx is not None:
            print("45137 之前的 C2S（最近 20 帧）:")
            prev = [(_d, c, b) for _d, c, b in events[:idx] if _d == "C2S"]
            for _d, c, b in prev[-20:]:
                print("   C2S %d len=%d %s" % (c, len(b), b.hex()[:120]))
        else:
            print("!! 未捕获到 45137")


if __name__ == "__main__":
    main()
