# -*- coding: utf-8 -*-
"""解析 capture_6v6_flash 抓包中的 Flash 会话帧（重同步）。

输出:
  1. C2S 帧列表（len + 前 24 字节）
  2. S2C 帧重同步结果，寻找大帧（init）
  3. 尝试用固定 KEY / 会话 KEY 解密
"""
import hashlib
import re
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")
import flash_crypto as fc  # noqa: E402

PATH = r"C:\pktcap\capture_6v6_flash\game_20261120_220816.txt"
RX = re.compile(
    r"\[(\d\d:\d\d:\d\d)\]\s*(C2S|S2C)\s*([\d\.]+):(\d+)\s*(?:→|->)\s*([\d\.]+):(\d+)"
    r"\s*\|\s*(\d+)\s*字节\s*\|\s*([0-9a-fA-F]*)")


def load(local_port):
    c2s = bytearray()
    s2c = bytearray()
    with open(PATH, "rb") as f:
        for raw in f:
            m = RX.search(raw.decode("utf-8", "replace"))
            if not m:
                continue
            ts, d, ip1, p1, ip2, p2, nb, hx = m.groups()
            if p1 == local_port:
                c2s += bytes.fromhex(hx)
            if p2 == local_port:
                s2c += bytes.fromhex(hx)
    return bytes(c2s), bytes(s2c)


def parse_frames(buf, resync=True):
    out = []
    i = 0
    breaks = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if 5 <= ln <= 200000 and i + ln <= len(buf):
            out.append((i, ln, buf[i + 4:i + ln]))
            i += ln
            continue
        if not resync:
            break
        # 重同步：向前找下一个合理长度
        found = False
        for j in range(i + 1, min(i + 64, len(buf) - 4)):
            ln2 = int.from_bytes(buf[j:j + 4], "big")
            if 5 <= ln2 <= 200000 and j + ln2 <= len(buf):
                breaks += 1
                i = j
                found = True
                break
        if not found:
            break
    return out, breaks


def main():
    for port in ("3075",):
        c2s, s2c = load(port)
        print("port", port, "c2s", len(c2s), "s2c", len(s2c))
        cf, cb = parse_frames(c2s)
        print("C2S frames", len(cf), "resync", cb)
        for idx, (off, ln, body) in enumerate(cf[:25]):
            print("  C2S[%d] off=%d len=%d body=%s" % (idx, off, ln, body[:24].hex()))
        sf, sb = parse_frames(s2c)
        print("S2C frames", len(sf), "resync", sb)
        big = [(o, ln, b) for o, ln, b in sf if ln > 400]
        print("S2C big frames:", [(o, ln) for o, ln, b in big[:10]])
        for idx, (off, ln, body) in enumerate(sf[:15]):
            print("  S2C[%d] off=%d len=%d body=%s" % (idx, off, ln, body[:40].hex()))
        # 尝试固定KEY解密 C2S / S2C 帧
        for name, frames in (("C2S", cf), ("S2C", sf)):
            print(name, "fixed-key decode:")
            for idx, (off, ln, body) in enumerate(frames[:8]):
                try:
                    pt = fc.m_decrypt(body, fc.KEY)
                    print("   [%d] len=%d pt=%s" % (idx, ln, pt[:32].hex()))
                except Exception as e:
                    print("   [%d] fail %r" % (idx, str(e)[:40]))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
