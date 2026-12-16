# -*- coding: utf-8 -*-
"""离线回放回归测试：把真实 3v3 抓包的 S2C 战斗帧喂给 flash_bot.battle()，
验证：1) 会用真实场上宠出招；2) 阵亡后 2407 换宠目标与真实客户端一致；3) 正常收到 2506。

不联网、不占账号。
"""
import hashlib
import json
import sys
import threading
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")
sys.path.insert(0, r"E:\seer研究室\work")

import flash_crypto as fc  # noqa: E402
import tmf_client as C  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402
import analyze_41635_deep as AD  # noqa: E402


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def load_capture(path, port):
    """返回 (c2s_bytes, s2c_bytes)，从 sniff 文本重组。"""
    RX = AD.RX
    c2s, s2c = bytearray(), bytearray()
    with open(path, "rb") as f:
        for line in f:
            m = RX.search(line.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            if d == "C2S" and p1 == port:
                c2s += data
            elif d == "S2C" and p2 == port:
                s2c += data
    return bytes(c2s), bytes(s2c)


class FakeSock:
    """按真实抓包时间戳节奏投递 S2C 帧（否则 battle 会在收到 2506 前来不及出招）。"""

    def __init__(self, frames, start_ts=None):
        self.frames = list(frames)
        self.closed = False
        self.sent = []
        self.start = time.time()
        self.first_ts = start_ts or 0.0

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, n):
        if not self.frames:
            return b""
        due, _frame = self.frames[0]
        wait = (self.start + due) - time.time()
        while wait > 0:
            time.sleep(min(wait, 0.05))
            wait = (self.start + due) - time.time()
        _due, frame = self.frames.pop(0)
        return frame

    def settimeout(self, t):
        pass

    def shutdown(self, how):
        pass

    def close(self):
        self.closed = True


class FakeSess:
    def __init__(self, uid, key, frames):
        self.uid = uid
        self.key = key
        self.state = 0
        self.lock = threading.Lock()
        self.sent = []
        self.sock = FakeSock(frames)
        self.init_body = b""


def main():
    capture = r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    port = "5302"
    c2s_raw, s2c_raw = load_capture(capture, port)
    init = None
    for pt in AD.split(s2c_raw, fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("FAIL: 找不到 init")
        return 1
    body = init[13:]
    my_uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(my_uid))).encode()).hexdigest()[:10].encode()
    _end, pets = parse_pet_segments(init[13:])
    print("uid=%08X pets=%d" % (my_uid, len(pets)))

    frames_json = json.load(open(r"E:\seer研究室\work\battle_3v3_frames.json",
                                 encoding="utf-8"))
    # 真实客户端动作（C2S）：2405/2407
    real_c2s = []
    for f in frames_json:
        if f["dir"] != "C2S":
            continue
        pt = bytes.fromhex(f["hex"])
        cmd = int.from_bytes(pt[1:5], "big")
        b = pt[13:]
        if cmd in (2405, 2407):
            real_c2s.append((cmd, b))
    print("真实客户端动作:", [("%d:%s" % (c, b.hex())) for c, b in real_c2s])

    # 构造 S2C 帧序列（含 2504/2505/2595/2506）
    def _ts_sec(ts):
        try:
            hh, mm, ss = ts.split(":")
            return int(hh) * 3600 + int(mm) * 60 + float(ss)
        except Exception:  # noqa: BLE001
            return 0.0

    wire = []
    _first = None
    for f in frames_json:
        if f["dir"] != "S2C":
            continue
        pt = bytes.fromhex(f["hex"])
        cmd = int.from_bytes(pt[1:5], "big")
        fb = pt[13:]
        _t = _ts_sec(f["ts"])
        if _first is None:
            _first = _t
        wire.append((_t - _first, fc.pack_frame(cmd, my_uid, fb, 0, key)[0]))

    from flash_bot import FlashBot
    bot = FlashBot(my_uid, 1, 1)
    bot.sess = FakeSess(my_uid, key, wire)
    bot.pets = pets
    # 真实抓包中的出战 3 只
    team = [0x6AF01B46, 0x6AF01B47, 0x6AF01B48]
    bot.battle_team = team
    bot.core_pet = 0x6AF01B48
    opp = 0x045AA27D
    t0 = time.time()
    ok = bot.battle(opp, 60.0)
    dt = time.time() - t0
    # bot.send 记录在 events；用 sess.sock.sent 解析
    actions = []
    for raw in bot.sess.sock.sent:
        try:
            info = fc.unpack_frame(raw, key)
            cmd = info.get("cmd")
            b = info.get("body") or b""
            if cmd in (2405, 2407):
                actions.append((cmd, b))
        except Exception:  # noqa: BLE001
            pass
    print("bot.battle 返回:", ok, "耗时 %.1fs" % dt)
    print("我方动作:", [("%d:%s" % (c, b.hex())) for c, b in actions])
    print("stat_rounds=%s stat_won=%s end_reason=%s"
          % (bot.stat_rounds, bot.stat_won, getattr(bot, "end_reason", None)))

    # 断言：
    # 1) 2506 正常处理（battle 返回 True）
    # 2) 阵亡后换宠顺序与真实队伍一致（46 -> 47 -> 48）
    fail = []
    if not ok:
        fail.append("battle 未正常结束（未处理 2506）")
    targets = [int.from_bytes(b[:4], "big") for c, b in actions if c == 2407 and len(b) >= 4]
    expected = [0x6AF01B47, 0x6AF01B48]
    if targets[:2] != expected:
        fail.append("换宠顺序不符: %s != %s"
                    % (["%08X" % t for t in targets], ["%08X" % t for t in expected]))
    for t in targets:
        if t not in (0x6AF01B46, 0x6AF01B47, 0x6AF01B48):
            fail.append("换宠目标不在真实队伍: %08X" % t)
    if fail:
        print("FAIL:", "; ".join(fail))
        return 1
    print("PASS: 回放战斗流程正常（死亡检测 + 换宠顺序 %s 与真实队伍一致）"
          % ["%08X" % t for t in targets])
    return 0



if __name__ == "__main__":
    raise SystemExit(main())
