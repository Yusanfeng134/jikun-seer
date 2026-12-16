# -*- coding: utf-8 -*-
"""离线分析真实 3v3 战斗：解密抓包 → 导出完整战斗帧 → 用 BattleFSM 回放。

用法:
  python dump_battle_frames.py <capture.txt> <local_port> [out.json]

输出:
  E:\\seer研究室\\work\\battle_3v3_frames.json  （完整帧 hex，供后续分析）
  控制台打印 FSM 状态变化（my_active/hp/must_switch/event）
"""
import hashlib
import json
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")
import flash_crypto as fc  # noqa: E402
from seerproto.battle_fsm import BattleFSM  # noqa: E402

RX = re.compile(
    r"\[(\d\d:\d\d:\d\d(?:\.\d+)?)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*(?:字节)?\s*\|\s*([0-9a-fA-F]*)")


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def load(path, local_port):
    c2s = {"buf": bytearray(), "ts": []}
    s2c = {"buf": bytearray(), "ts": []}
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
                c2s["buf"] += data
                c2s["ts"].append((len(c2s["buf"]), ts))
            if p2 == local_port:
                s2c["buf"] += data
                s2c["ts"].append((len(s2c["buf"]), ts))
    return c2s, s2c


def ts_at(ts_list, pos):
    for end, ts in ts_list:
        if pos < end:
            return ts
    return ts_list[-1][1] if ts_list else "?"


def split(buf, ts_list, key):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if not (5 <= ln <= 8 * 1024 * 1024) or i + ln > len(buf):
            break
        try:
            pt = fc.m_decrypt(bytes(buf[i + 4:i + ln]), key)
        except Exception:
            break
        out.append((ts_at(ts_list, i), ln, pt))
        i += ln
    return out


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    port = sys.argv[2] if len(sys.argv) > 2 else "14880"
    out_json = sys.argv[3] if len(sys.argv) > 3 else r"E:\seer研究室\work\battle_3v3_frames.json"
    c2s, s2c = load(path, port)
    # 会话 key
    init = None
    for ts, ln, pt in split(s2c["buf"], s2c["ts"], fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("no init"); return 1
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    print("uid=%08X init=%d" % (uid, len(body)), flush=True)

    frames = []
    for name, buf, ts_list in (("C2S", c2s["buf"], c2s["ts"]),
                               ("S2C", s2c["buf"], s2c["ts"])):
        for ts, ln, pt in split(buf, ts_list, key):
            ver = pt[0]
            cmd = int.from_bytes(pt[1:5], "big") if len(pt) >= 5 else -1
            body2 = pt[13:] if len(pt) > 13 else b""
            frames.append({"ts": ts, "dir": name, "cmd": cmd,
                           "len": ln, "hex": pt.hex()})
    # 找战斗区间
    idx_start = next((i for i, f in enumerate(frames)
                      if f["dir"] == "S2C" and f["cmd"] == 2504), None)
    if idx_start is None:
        print("找不到 2504 战斗开始"); return 1
    idx_end = next((i for i in range(idx_start, len(frames))
                    if frames[i]["dir"] == "S2C" and frames[i]["cmd"] == 2506), len(frames) - 1)
    battle = frames[idx_start:idx_end + 1]
    json.dump(battle, open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("战斗帧 %d 个（%s ~ %s），已保存 %s"
          % (len(battle), battle[0]["ts"], battle[-1]["ts"], out_json), flush=True)

    # FSM 回放
    fsm = BattleFSM(uid)
    print("\n===== FSM 回放 =====")
    for f in battle:
        cmd = f["cmd"]
        body2 = bytes.fromhex(f["hex"])[13:]
        if f["dir"] == "S2C" and cmd in (2504, 2595, 2505, 2506, 2404, 2407, 2394, 2002, 2003):
            try:
                fsm.on_frame("S", cmd, body2)
            except Exception as e:
                print("  [%s] cmd=%d 解析异常 %r" % (f["ts"], cmd, str(e)[:60]))
                continue
            if cmd in (2504, 2595, 2505, 2407):
                st = fsm.state
                print("  [%s] S2C %d len=%d active=%08X opp=%08X must_switch=%s event=%s hp=%s"
                      % (f["ts"], cmd, len(body2),
                         getattr(st, "my_active", 0) or 0,
                         getattr(st, "opp_active", 0) or 0,
                         getattr(st, "must_switch", None),
                         getattr(st, "event", None),
                         getattr(st, "hp", {})))
        elif f["dir"] == "C2S" and cmd in (2405, 2406, 2407, 2394, 2404):
            print("  [%s] C2S %d body=%s" % (f["ts"], cmd, f["hex"][26:][:20]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
