# -*- coding: utf-8 -*-
"""
Flash 版赛尔号客户端 - 编解码器

逆向结论（2026-11-20）：

帧结构:  [4字节长度(大端)][body]

body 内含两个「子包通道」：
  通道A: a3 e0 66 + 数据 + e0
  通道B: 9e bd b5 8c (会话魔数) + 数据

14 字节帧（最典型）:
  9e bd b5 8c | A | B | C | a3 e0 66 | D | E | F | e0
  └─ 通道B ──┘ └数据┘  └─ 通道A ──┘  └数据┘
  偏移:  0-3      4   5   6     7-9      10  11  12 13

18 字节帧:
  S0 | 26 | X | Y | TYPE | a3 e0 66 | D | E | F | e0 | 9e bd b5 8c | S1 | S2

22 字节帧:
  ... | a3 e0 66 | D | E | F | e0 | 9e bd b5 8c ...

26 字节帧（回合标记）:
  a3 e0 66 | D E F | e0 | 9e bd b5 8c | ...

实测统计（278 帧）:
  帧长   数量   A通道位置  B通道位置
  14     102    7          0
  18      87    5          12
  22      34    11         18
  26      36    0          7
  30       9    7          14
  34       4    9          16
  94       4    21         (多个)
"""
import struct
from collections import Counter, namedtuple

# ──────────────────────────────────────────────────────── 常量

ANCHOR_A = b"\xa3\xe0\x66"          # 通道A锚点（每帧必含）
ANCHOR_B = b"\x9e\xbd\xb5\x8c"      # 通道B锚点（会话魔数，每帧必含）
TERM = 0xE0                          # 子包结束标记

# 帧长 → (A通道偏移, B通道偏移)，None 表示多次出现
FRAME_LAYOUT = {
    14: (7, 0),
    18: (5, 12),
    22: (11, 18),
    26: (0, 7),
    30: (7, 14),
    34: (9, 16),
    38: (7, 14),
    66: (None, None),
    94: (21, None),
}

# 帧长语义（从回合结构推导）
FRAME_ROLE = {
    14: "skills",     # 技能/操作（102 帧，最多）
    18: "select",     # 技能选择/确认
    22: "sync",       # 状态同步
    26: "round",      # 回合开始/结束
    30: "event",      # 特殊事件
    34: "init",       # 战斗初始化
    38: "special",
    66: "bulk",
    94: "full_sync",  # 全量状态同步
}

# 18 字节帧里的 TYPE → 技能字节（实测一对一）
TYPE_TO_SKILL = {
    0x03: "66075e",
    0x06: "06c740",
    0x08: "06f24d",
    0x18: "267243",
    0x24: "267243",
}

# 观察到的技能字节（14 字节帧偏移 10-12）
SKILL_BYTES_14 = {
    "c68755": 68,     # 最常用（普攻）
    "46a259": 17,
    "26b151": 5,
    "66335b": 3,
    "26675e": 3,
    "a6a254": 2,
    "067140": 1,
}


# ──────────────────────────────────────────────────────── 帧层

def pack_frame(body: bytes) -> bytes:
    """打包：[4字节长度][body]"""
    return struct.pack(">I", len(body) + 4) + body


def split_stream(stream: bytes):
    """
    从字节流切出帧。
    返回 (frames, remainder)
    """
    out = []
    i = 0
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if fl < 4 or fl > 65535:
            i += 1
            continue
        if i + fl > len(stream):
            break
        out.append(stream[i + 4:i + fl])
        i += fl
    return out, stream[i:]


# ──────────────────────────────────────────────────────── 解析

SubPacket = namedtuple("SubPacket", "channel data")

Frame = namedtuple(
    "Frame", "raw length role anchor_a anchor_b channel_a channel_b")


def find_all(body: bytes, pat: bytes):
    out = []
    i = 0
    while True:
        j = body.find(pat, i)
        if j < 0:
            return out
        out.append(j)
        i = j + 1


def parse_subpacket(body: bytes, idx: int, anchor: bytes):
    """
    解析一个子包：anchor + data + TERM(0xE0)
    返回 data 字节（不含 anchor 和 TERM）
    """
    start = idx + len(anchor)
    end = body.find(bytes([TERM]), start)
    if end < 0:
        end = len(body)
    return body[start:end]


def parse_frame(body: bytes) -> Frame:
    """解析单个帧 body。"""
    role = FRAME_ROLE.get(len(body), "unknown")

    a_positions = find_all(body, ANCHOR_A)
    b_positions = find_all(body, ANCHOR_B)

    ch_a = []
    for p in a_positions:
        ch_a.append(parse_subpacket(body, p, ANCHOR_A))

    ch_b = []
    for p in b_positions:
        ch_b.append(parse_subpacket(body, p, ANCHOR_B))

    return Frame(
        raw=body,
        length=len(body),
        role=role,
        anchor_a=a_positions,
        anchor_b=b_positions,
        channel_a=ch_a,
        channel_b=ch_b,
    )


# ──────────────────────────────────────────────────────── 技能解码

def decode_skill14(frame) -> dict:
    """
    14 字节帧: 9ebdb58c A B C a3e066 D E F e0
    技能字节在偏移 10-12
    """
    if frame.length != 14:
        return None
    return {
        "prefix14": frame.raw[4:7].hex(),
        "skill": frame.raw[10:13].hex(),
        "round_flag": frame.raw[6] >> 4,
        "status": frame.raw[12] >> 4,
    }


def decode_skill18(frame) -> dict:
    """
    18 字节帧: S0 26 X Y TYPE a3e066 D E F e0 9ebdb58c S1 S2
    """
    if frame.length != 18:
        return None
    if frame.raw[5:8] != ANCHOR_A:
        return None
    if frame.raw[12:16] != ANCHOR_B:
        return None
    return {
        "seq": frame.raw[0],
        "type": frame.raw[4],
        "skill": frame.raw[8:11].hex(),
        "status": frame.raw[16:18].hex(),
    }


def classify(frame) -> dict:
    """通用分类。"""
    f = frame
    info = {
        "len": f.length,
        "role": f.role,
        "has_a": len(f.anchor_a) > 0,
        "has_b": len(f.anchor_b) > 0,
    }
    if f.length == 14:
        d = decode_skill14(f)
        if d:
            info.update(d)
            info["kind"] = "skill14"
    elif f.length == 18:
        d = decode_skill18(f)
        if d:
            info.update(d)
            info["kind"] = "skill18"
    elif f.length == 26:
        info["kind"] = "round"
        info["marker"] = f.raw[3:6].hex()
    else:
        info["kind"] = "frame%d" % f.length
    return info


# ──────────────────────────────────────────────────────── 构造

def build_skill14(session: bytes, payload: bytes, skill: bytes) -> bytes:
    """
    构造 14 字节技能帧。
    session: 4 字节会话魔数（如 9ebdb58c）
    payload: 3 字节（偏移 4-6）
    skill:   3 字节技能数据（偏移 10-12）
    """
    assert len(session) == 4
    assert len(payload) == 3
    assert len(skill) == 3
    body = (session + payload + ANCHOR_A + skill + bytes([TERM]))
    assert len(body) == 14, len(body)
    return body


def build_skill18(session: bytes, seq: int, ftype: int,
                  mid: bytes, skill: bytes, status: bytes) -> bytes:
    """
    构造 18 字节技能帧。
    seq:    序号
    ftype:  类型（偏移 4）
    mid:    3 字节（偏移 1-3）
    skill:  3 字节技能数据
    status: 2 字节状态
    """
    assert len(session) == 4
    body = (bytes([seq]) + mid + bytes([ftype]) + ANCHOR_A
            + skill + bytes([TERM]) + session + status)
    assert len(body) == 18, len(body)
    return body


def build_heartbeat(session: bytes, payload: bytes, skill: bytes) -> bytes:
    """心跳 = 14 字节技能帧格式。"""
    return build_skill14(session, payload, skill)


# ──────────────────────────────────────────────────────── 自测

def _selftest():
    cap = r"C:\pktcap\flash_bi\final_093458.bin"
    import os
    if not os.path.exists(cap):
        print("无测试数据")
        return
    d = open(cap, "rb").read()
    pos = 0
    ups = []
    while pos + 3 <= len(d):
        di = d[pos]
        ln = struct.unpack(">H", d[pos + 1:pos + 3])[0]
        pos += 3
        if ln <= 0 or pos + ln > len(d):
            break
        if di == 1:
            ups.append(d[pos:pos + ln])
        pos += ln

    frames = []
    for seg in ups:
        fs, _rem = split_stream(seg)
        frames.extend(fs)

    print("解析出 %d 帧" % len(frames))

    roles = Counter()
    skills14 = Counter()
    skills18 = Counter()
    for body in frames:
        f = parse_frame(body)
        info = classify(f)
        roles[info["kind"]] += 1
        if info["kind"] == "skill14":
            skills14[info["skill"]] += 1
        elif info["kind"] == "skill18":
            skills18[info["skill"]] += 1

    print("\n帧种类:")
    for k, v in roles.most_common():
        print("  %-10s %d" % (k, v))

    print("\n14字节技能 TOP:  %s" % dict(skills14.most_common(5)))
    print("18字节技能 TOP:  %s" % dict(skills18.most_common(5)))

    # 构造测试
    print("\n构造测试:")
    body = build_skill14(bytes.fromhex("9ebdb58c"),
                         bytes.fromhex("a6c61e"),
                         bytes.fromhex("c68755"))
    print("  build_skill14 -> %s (len=%d)" % (body.hex(), len(body)))
    assert body.hex() == "9ebdb58ca6c61ea3e066c68755e0"

    body2 = build_skill18(bytes.fromhex("9ebdb58c"), 0x76, 0x18,
                          bytes.fromhex("26864d"),
                          bytes.fromhex("267243"),
                          bytes.fromhex("e606"))
    print("  build_skill18 -> %s (len=%d)" % (body2.hex(), len(body2)))
    print("\n✅ 编解码自测通过")


if __name__ == "__main__":
    _selftest()
