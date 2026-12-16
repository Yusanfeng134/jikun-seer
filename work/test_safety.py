# -*- coding: utf-8 -*-
"""离线安全逻辑测试：构造“BP 未被采纳（服务器队伍 id 与选人不同）”的 2505，
验证客户端会主动认输（发送 2593/2594）而不是继续无效出招/等超时。
"""
import hashlib
import json
import sys
import time

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")
sys.path.insert(0, r"E:\seer研究室\work")

import flash_crypto as fc  # noqa: E402
import analyze_41635_deep as AD  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402


class FakeSock:
    def __init__(self, frames):
        self.frames = list(frames)
        self.sent = []

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, n):
        if not self.frames:
            time.sleep(0.2)
            if time.time() - self.start < 60:
                raise TimeoutError("no data")
            return b""
        due, frame = self.frames[0]
        wait = due - (time.time() - self.start)
        while wait > 0:
            time.sleep(min(wait, 0.05))
            wait = due - (time.time() - self.start)
        self.frames.pop(0)
        return frame

    def settimeout(self, t):
        pass

    def shutdown(self, how):
        pass

    def close(self):
        pass


class FakeSess:
    def __init__(self, uid, key, frames):
        import threading
        self.uid = uid
        self.key = key
        self.state = 0
        self.lock = threading.Lock()
        self.sent = []
        self.sock = FakeSock(frames)
        self.init_body = b""


def main():
    capture = r"C:\pktcap\capture_action\sniff_20261121_152105.txt"
    RX = AD.RX
    s2c = bytearray()
    with open(capture, "rb") as f:
        for line in f:
            m = RX.search(line.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            try:
                data = bytes.fromhex(hx)
            except ValueError:
                continue
            if d == "S2C" and p2 == "5302":
                s2c += data
    init = None
    for pt in AD.split(bytes(s2c), fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    body = init[13:]
    my_uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")

    def s32(v):
        return v - (1 << 32) if v >= (1 << 31) else v

    key = hashlib.md5(str(s32(s32(seed) ^ s32(my_uid))).encode()).hexdigest()[:10].encode()
    _e, pets = parse_pet_segments(init[13:])
    frames_json = json.load(open(r"E:\seer研究室\work\battle_3v3_frames.json",
                                 encoding="utf-8"))
    # 取第一个 2504 与第一个 2505
    wire = []
    first = None
    got_2504 = got_2505 = False
    for f in frames_json:
        if f["dir"] != "S2C":
            continue
        pt = bytes.fromhex(f["hex"])
        cmd = int.from_bytes(pt[1:5], "big")
        fb = pt[13:]
        if cmd == 2504 and not got_2504:
            got_2504 = True
        elif cmd == 2505 and not got_2505:
            got_2505 = True
            # 篡改 changehps 里的我方 id，模拟“服务器队伍 ≠ 我们的选人”
            for real_ct in (0x6AF01B46, 0x6AF01B47, 0x6AF01B48):
                fb = fb.replace(real_ct.to_bytes(4, "big"),
                                (0x11111111 + real_ct % 100).to_bytes(4, "big"))
        elif not (got_2504 and got_2505):
            continue
        t = float(f["ts"].split(":")[-1]) if False else len(wire) * 1.0
        wire.append((t, fc.pack_frame(cmd, my_uid, fb, 0, key)[0]))
        if got_2505:
            break
    # 调试：确认篡改后的 2505 里我方 changehps
    try:
        from seerproto import battle as _b
        for _t, _fr in wire:
            _info = fc.unpack_frame(_fr, key)
            if _info.get("cmd") == 2505:
                _d = _b.decode_use_skill_info(_info.get("body") or b"")
                for _seg in _d.get("segments") or []:
                    print("  [test] uid=%s ch=%s" % (
                        _seg.get("userID"),
                        ["%08X" % (c.get("id") or 0) for c in (_seg.get("changehps") or [])]))
                break
    except Exception as _e:  # noqa: BLE001
        print("  [test] 调试异常", repr(_e)[:80])

    from flash_bot import FlashBot
    bot = FlashBot(my_uid, 1, 1)
    sess = FakeSess(my_uid, key, wire)
    sess.sock.start = time.time()
    bot.sess = sess
    bot.pets = pets
    bot.battle_team = [0x22222222, 0x33333333, 0x44444444]  # 故意与服务器队伍不同
    bot.core_pet = 0x6AF01B48
    t0 = time.time()
    ok = bot.battle(0x045AA27D, 30.0)
    dt = time.time() - t0
    sent = []
    for raw in sess.sock.sent:
        try:
            info = fc.unpack_frame(raw, key)
            sent.append(int(info.get("cmd")))
        except Exception:  # noqa: BLE001
            pass
    print("battle 返回=%s 耗时 %.1fs 发送命令=%s" % (ok, dt, sent))
    has_surrender = 2593 in sent or 2594 in sent
    if has_surrender and dt < 35:
        print("PASS: BP 不匹配时快速安全认输（%s）" % sent)
        return 0
    print("FAIL: 未按预期认输 / 太慢")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
