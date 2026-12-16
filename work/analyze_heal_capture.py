# -*- coding: utf-8 -*-
"""分析“回血动作”抓包：对比命令直方图，找出新增/可疑的 C2S 命令及其 S2C 响应。

用法：
  python analyze_heal_capture.py <sniff.txt> <local_port>
输出：
  - C2S 命令直方图（按出现次数）
  - 所有 len<=32 的重复命令片段（回血动作通常是 4~8B 小包）
  - 与“已知 idle 基线”差异（内置基线来自 capture_action 的命令集合）
"""
import hashlib
import sys
from collections import Counter, defaultdict

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import flash_crypto as fc  # noqa: E402
import analyze_41635_deep as AD  # noqa: E402

# 已知“大厅 idle + 战斗”抓包中出现过的命令（基线，来自 capture_action）
BASELINE = {
    40002, 2301, 2051, 46046, 4047, 4475, 42023, 3405, 42399, 41080, 2707, 9134,
    41249, 47342, 9363, 9015, 41206, 2313, 2303, 45144, 43706, 1022, 2192, 2003,
    2441, 2405, 41253, 1016, 41228, 9414, 41162, 41885, 41252, 2002, 2001, 45137,
    45139, 41635, 2404, 2407, 40001, 1001, 1002, 47136, 2593, 2594, 45143, 2503,
    2504, 2505, 2406,
}


def s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def load(path, port):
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


def split(buf, key):
    out = []
    i = 0
    while i + 4 <= len(buf):
        ln = int.from_bytes(buf[i:i + 4], "big")
        if ln < 17 or i + ln > len(buf):
            break
        try:
            pt = fc.m_decrypt(buf[i + 4:i + ln], key)
        except Exception:
            break
        out.append(pt)
        i += ln
    return out


def main():
    path = sys.argv[1]
    port = sys.argv[2]
    c2s, s2c = load(path, port)
    init = None
    for pt in split(s2c, fc.KEY):
        if len(pt) > 1000 and int.from_bytes(pt[1:5], "big") == 1001:
            init = pt
            break
    if not init:
        print("找不到 init（local_port 可能不对）")
        return 1
    body = init[13:]
    uid = int.from_bytes(body[:4], "big")
    seed = int.from_bytes(body[-4:], "big")
    key = hashlib.md5(str(s32(s32(seed) ^ s32(uid))).encode()).hexdigest()[:10].encode()
    cframes = [(int.from_bytes(pt[1:5], "big"), pt[13:]) for pt in split(c2s, key)]
    sframes = [(int.from_bytes(pt[1:5], "big"), pt[13:]) for pt in split(s2c, key)]
    print("uid=%08X C2S=%d S2C=%d" % (uid, len(cframes), len(sframes)))
    cnt = Counter(c for c, _ in cframes)
    print("\nC2S 命令直方图:")
    print(cnt.most_common(50))
    new_cmds = [(c, n) for c, n in cnt.items() if c not in BASELINE]
    print("\n不在已知基线中的命令（回血候选）:", new_cmds)
    print("\n小包命令明细（len<=16，按命令分组）:")
    by_cmd = defaultdict(list)
    for c, b in cframes:
        if len(b) <= 16:
            by_cmd[c].append(b.hex())
    for c, items in sorted(by_cmd.items(), key=lambda kv: -len(kv[1])):
        print("  cmd=%-6d n=%-3d samples=%s" % (c, len(items), items[:5]))
    # 对应 S2C 里含小数值（HP/数量）的响应：打印 2313/新命令的响应
    print("\n新命令的 S2C 响应样本（按时间邻近匹配不到时为空）:")
    for cand, _n in new_cmds:
        resp = [(c, b) for c, b in sframes if c == cand][:3]
        for c, b in resp:
            print("  S2C cmd=%d len=%d body=%s" % (c, len(b), b.hex()[:100]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
