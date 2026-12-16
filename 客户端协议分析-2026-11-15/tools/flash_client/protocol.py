# -*- coding: utf-8 -*-
"""
Flash 版赛尔号客户端 - 协议定义

逆向成果（2026-11-20）：
  帧结构:   [4字节长度(大端)][body]
  子包结构: body 内含两个通道
    A 通道: a3 e0 66 + 3字节数据 + e0
    B 通道: 9e bd b5 8c (会话魔数) + 数据
  字节编码: [高4位: 数据][低4位: 类型标记]
    低4位 = 6  → 主数据
    低4位 = c  → 副数据
    低4位 = 0  → 分隔符

18 字节帧（战斗操作）:
  [0]     序列号   0x22~0x7f
  [1]     0x26 / 0xcb
  [2]     数据
  [3]     数据
  [4]     ★类型    0x03/0x06/0x08/0x18/0x24
  [5-7]   a3 e0 66  固定锚点
  [8-10]  ★技能数据
  [11]    e0
  [12-15] 9e bd b5 8c  会话
  [16-17] 状态
"""

import struct

# ---- 协议魔数
ANCHOR_SKILL = b"\xa3\xe0\x66"      # 技能通道锚点
SESSION_MAGIC = b"\x9e\xbd\xb5\x8c"  # 会话标识（连接时由服务器分配）

# ---- 帧类型（18 字节帧的偏移 4）
FRAME_TYPE_SKILL = {
    0x03: "66075e",
    0x06: "06c740",
    0x08: "06f24d",
    0x18: "267243",
    0x24: "267243",
}

# ---- 已知技能数据 → 猜测含义
SKILL_BYTES = {
    "c68755": "普攻/主技能",       # 68 次，最常用
    "46a259": "技能A",             # 17 次
    "26b151": "技能B",             # 5 次
    "267243": "技能C(type 0x18/0x24)",
    "66075e": "技能D(type 0x03)",
    "06c740": "技能E(type 0x06)",
    "06f24d": "技能F(type 0x08)",
    "46b057": "等待/防守",
    "060443": "回合标记",
}

# ---- 帧长度语义
FRAME_LEN_ROLE = {
    14: "技能/操作",
    18: "技能选择/确认",
    22: "状态同步",
    26: "回合开始/结束",
    30: "特殊事件",
    34: "战斗初始化",
    94: "全量状态同步",
}


def pack_frame(body: bytes) -> bytes:
    """打包成 TCP 帧：[4字节长度][body]"""
    return struct.pack(">I", len(body) + 4) + body


def split_frames(stream: bytes):
    """从字节流切出所有帧（返回 body 列表）。"""
    out = []
    i = 0
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if 4 <= fl <= 65535 and i + fl <= len(stream):
            out.append(stream[i + 4:i + fl])
            i += fl
        else:
            i += 1
    return out


def nibble_value(b: int):
    """拆解字节：[高4位数据, 低4位标记]"""
    return (b >> 4) & 0xF, b & 0xF


def decode_skill_14(frame: bytes):
    """解码 14 字节技能帧。

    结构: 9ebdb58c [A][B][C] a3e066 [D][E][F] e0
    """
    if len(frame) != 14:
        return None
    if frame[0:4] != SESSION_MAGIC:
        return None
    if frame[7:10] != ANCHOR_SKILL:
        return None
    if frame[13] != 0xE0:
        return None
    return {
        "kind": "skill14",
        "prefix": frame[4:7].hex(),
        "skill": frame[10:13].hex(),
        "round_flag": frame[6] >> 4,
        "status": frame[12] >> 4,
    }


def decode_skill_18(frame: bytes):
    """解码 18 字节技能帧。

    结构: [S0][26/cb][X][Y][TYPE] a3e066 [A][B][C] e0 9ebdb58c [S1][S2]
    """
    if len(frame) != 18:
        return None
    if frame[5:8] != ANCHOR_SKILL:
        return None
    if frame[11] != 0xE0:
        return None
    if frame[12:16] != SESSION_MAGIC:
        return None
    return {
        "kind": "skill18",
        "seq": frame[0],
        "type": frame[4],
        "skill": frame[8:11].hex(),
        "status": frame[16:18].hex(),
    }


def decode_frame(body: bytes):
    """通用解码。"""
    if len(body) == 14:
        return decode_skill_14(body)
    if len(body) == 18:
        return decode_skill_18(body)
    return {
        "kind": "frame%d" % len(body),
        "raw": body.hex(),
        "len": len(body),
        "has_anchor": ANCHOR_SKILL in body,
        "has_session": SESSION_MAGIC in body,
    }


if __name__ == "__main__":
    # 自测
    cap = r"C:\pktcap\flash_bi\final_093458.bin"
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

    files = []
    for seg in ups:
        files.extend(split_frames(seg))
    print("总帧: %d" % len(files))

    from collections import Counter
    kinds = Counter()
    skills14 = Counter()
    skills18 = Counter()
    for f in files:
        r = decode_frame(f)
        if not r:
            continue
        kinds[r["kind"]] += 1
        if r["kind"] == "skill14":
            skills14[r["skill"]] += 1
        elif r["kind"] == "skill18":
            skills18[r["skill"]] += 1

    print("\n帧种类: %s" % dict(kinds))
    print("\n14字节技能 TOP5:")
    for k, v in skills14.most_common(5):
        print("  %s x%d  (%s)" % (k, v, SKILL_BYTES.get(k, "?")))
    print("\n18字节技能 TOP5:")
    for k, v in skills18.most_common(5):
        print("  %s x%d  (%s)" % (k, v, SKILL_BYTES.get(k, "?")))
