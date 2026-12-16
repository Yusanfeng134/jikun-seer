"""巅峰之战（peakJihad）与战斗内指令的编解码。

依据：
  out\\peakjihad\\巅峰之战BP链路分析.md
  out\\socket-types\\CommandID.cs
  out\\battle-types\\*

命令与正文（全部 4 字节大端）：
  PEAK_JOIN  45137 : int[2] {1, fightType}
  PEAK_MATCH 45139 : int[3] {2, matchType, 0}
  PEAK_BP    45144 : int[8] {action, matchType, rivalUserID, pet0..pet4}
                     action 1=禁选(3只) 2=首发(1只) 3=出战(5只)
  USE_SKILL  2405  : int[1] 技能ID
  CHANGE_PET 2407  : int[1] catchTime（双向同号）

回包：
  PEAK_MATCH_NOTIFY 45141 : [matchType][rivalUserID][rivalScore]   3×BE32
  PEAK_BAN          45143 : [保留][我方被禁×3]                     4×BE32
  PEAK_QUIT_ROOM    45140 : [mode][quitUserID][reason]             3×BE32
  PEAK_FIRST_OVERTIME 42282 : [保留2][随机首发×1]                  3×BE32
  PEAK_PICK_OVERTIME  42283 : [保留2][随机出战×5]                  7×BE32
  PEAK_BAN_OVERTIME   42284 : [保留2][随机禁选×3]                  5×BE32
"""

from __future__ import annotations

from .codec import ByteReader, ByteWriter

# ---- 命令码常量（与 commands.BY_NAME 一致，这里写成字面量便于独立引用） ----
CMD_PEAK_JOIN = 45137
CMD_PEAK_MATCH = 45139
CMD_PEAK_QUIT_ROOM = 45140
CMD_PEAK_MATCH_NOTIFY = 45141
CMD_PEAK_ROOM_READY = 45142
CMD_PEAK_BAN = 45143
CMD_PEAK_BP = 45144
CMD_PEAK_FIRST_OVERTIME = 42282
CMD_PEAK_PICK_OVERTIME = 42283
CMD_PEAK_BAN_OVERTIME = 42284
CMD_PEAK_OVERTIMEQUIT = 45148
CMD_PEAKJIHAD_SURRENDER = 2593
CMD_PEAKJIHAD_SURRENDER_ENDFIGHT = 2594

CMD_USE_SKILL = 2405
CMD_CHANGE_PET = 2407
CMD_USE_PET_ITEM = 2406
CMD_NOTE_USE_SKILL = 2505
CMD_NOTE_START_FIGHT = 2504
CMD_NOTE_READY_TO_FIGHT = 2503
CMD_FIGHT_OVER = 2506
CMD_NOTE_BATTLE_BUFF = 2595

# GetMatchType 映射（PeakJihadMatchManager.GetMatchType）
PEAK_FIGHT_TYPE_3V3 = 1
PEAK_FIGHT_TYPE_6V6WILD = 2
PEAK_FIGHT_TYPE_6V6COMPETITIVE = 3
PEAK_FIGHT_TYPE_FREE = 4
PEAK_FIGHT_TYPE_6V6WILDRELAX = 11
PEAK_FIGHT_TYPE_6V6COMPETITIVE_FREE = 12
PEAK_FIGHT_TYPE_NEWPEAK = 107

BP_ACTION_BAN = 1
BP_ACTION_FIRST = 2
BP_ACTION_PICK = 3


def match_type_of_peak_type(peak_type: int) -> int:
    """复刻客户端 GetMatchType(PeakJihadType)。PeakJihadType 取值见报告 §4.4。"""
    if peak_type in (1, 7):        # _3v3=1, _otherFight=7
        return 1
    if peak_type == 6:             # _Free=6
        return 3
    return 2                       # 其余 6v6


# ---------- 请求编码 ----------
def encode_peak_join(fight_type: int) -> bytes:
    w = ByteWriter()
    w.write_int_list([1, fight_type])
    return w.to_bytes()


PEAK_MATCH_OP_START = 1
PEAK_MATCH_OP_CANCEL = 2


def encode_peak_match(match_type: int, op: int = PEAK_MATCH_OP_START) -> bytes:
    """45139 请求正文（12 字节）：`{op, matchType, 0}`。

    `op`：1=开始匹配（实抓确认），2=取消匹配（取消分支代码确认）。
    """
    w = ByteWriter()
    w.write_int_list([op, match_type, 0])
    return w.to_bytes()


def encode_peak_bp_ban(match_type: int, rival_user_id: int, pets) -> bytes:
    pets = list(pets)[:3]
    pets += [0] * (3 - len(pets))
    return _bp_payload(BP_ACTION_BAN, match_type, rival_user_id, pets + [0, 0])


def encode_peak_bp_first(match_type: int, rival_user_id: int, pet0: int) -> bytes:
    return _bp_payload(BP_ACTION_FIRST, match_type, rival_user_id, [pet0, 0, 0, 0, 0])


def encode_peak_bp_pick(match_type: int, rival_user_id: int, pets) -> bytes:
    pets = list(pets)
    if len(pets) != 5:
        raise ValueError("PEAK_BP action=3 需要正好 5 只出战，实际 %d" % len(pets))
    return _bp_payload(BP_ACTION_PICK, match_type, rival_user_id, pets)


def _bp_payload(action: int, match_type: int, rival_user_id: int, p5) -> bytes:
    w = ByteWriter()
    w.write_int_list([action, match_type, rival_user_id] + list(p5))
    b = w.to_bytes()
    assert len(b) == 32, len(b)
    return b


def encode_use_skill(skill_id: int) -> bytes:
    return ByteWriter().write_i32(skill_id).to_bytes()


def encode_change_pet(catch_time: int) -> bytes:
    return ByteWriter().write_i32(catch_time).to_bytes()


# ---------- 回包解码 ----------
def decode_peak_match_notify(body: bytes) -> dict:
    r = ByteReader(body)
    return {
        "matchType": r.read_u32(),
        "rivalUserID": r.read_u32(),
        "rivalScore": r.read_u32(),
        # 客户端：matchType 为 3 或 4 时跳过 BP 直接进战斗
        "skip_bp": None,   # 由调用方按 matchType in (3,4) 判断
    }


def decode_peak_ban(body: bytes) -> dict:
    r = ByteReader(body)
    reserved = r.read_u32()
    return {
        "reserved": reserved,
        "my_banned": [r.read_u32() for _ in range(3)],
    }


def decode_peak_quit_room(body: bytes) -> dict:
    r = ByteReader(body)
    return {
        "mode": r.read_u32(),
        "quit_user_id": r.read_u32(),
        "reason": r.read_u32(),   # 0=掉线 / 1=主动退出（客户端语义）
    }


def _decode_reserved_then(body: bytes, n: int) -> dict:
    r = ByteReader(body)
    reserved = [r.read_u32() for _ in range(2)]
    return {"reserved": reserved, "pets": [r.read_u32() for _ in range(n)]}


def decode_peak_first_overtime(body: bytes) -> dict:
    return _decode_reserved_then(body, 1)


def decode_peak_pick_overtime(body: bytes) -> dict:
    return _decode_reserved_then(body, 5)


def decode_peak_ban_overtime(body: bytes) -> dict:
    return _decode_reserved_then(body, 3)


# ---------- 专家（精英）模式 BP：PVPFight proto 通道 ----------
#
# 依据：out\cmd-gaps\命令链缺口清扫.md（task-8）
#
# ⚠️ 这是**第二套 BP 协议**，不要和 45144 混：
#     3V3 / 6V6 巅峰 BP   → 45144 PEAK_BP（int[8]：action/matchType/rivalUserID/pets）
#     专家模式(精英) BP   → 41479 cs_proto_pvpfight_game_play + 41478/41480 推送
#
# 41479 的 `op_type` **不是客户端常量**，是服务端在 41478 里下发的 `optype_type`，
# 客户端原样回填。取值语义由专家 BP 面板的 4 阶段分支唯一确定：
EXPERT_BP_OP_TYPES = {
    1: "BAN  禁用自己的精灵（可选精灵池）",
    2: "PICK 选出战精灵（可选精灵池）",
    3: "BAN  禁用对方的 1 只（对方出战列表，防护位不可禁）",
    4: "PICK 设置 1 名首发（我方出战列表）",
}

# choose_pet_t.pet_opstatus_infos[].pet_opstatus / banpick_pet_t.pet_state
# 这些值来自专家 BP 面板的可选性判定（cmd-gaps 报告 §2.3），语义已证实于 UI 分支：
PET_STATE_DISABLED = 1     # 已禁用，不可选
PET_STATE_PICKED = 2       # 已选择
PET_STATE_PROTECTED = 5    # 防护位，不可被禁

EXPERT_BP_BATTLE_MODE = 107   # battle_mode == 107 => 专家/精英模式

CMD_PVPFIGHT_GAME_INIT_INFO = 41478
CMD_PVPFIGHT_GAME_PLAY = 41479
CMD_PVPFIGHT_GAME_TURN_OVER_NOTIFY = 41480
CMD_PVPFIGHT_RECONNECT = 41484

CHOOSE_PET_SLOTS = 2      # 41478/41480 里 choose_pet_infos 恒 2 个（双方各一）
PET_OPSTATUS_SLOTS = 7    # choose_pet_t 里 pet_opstatus_infos 恒 7 个
BANPICK_PET_IDS = 3       # choose_pet_t 里 pvpuser_ban_petids 恒 3 个


def encode_pvpfight_game_play(op_type: int, op_petid1: int, op_petid2: int = 0) -> bytes:
    """41479 请求正文（12 字节）：`op_type, op_petid1, op_petid2`。

    客户端每次提交 1~2 个 petId：`op_petid2` 只在"选择数 != 1"时才填。
    `op_type` 必须来自 41478 下发的 `optype_type`，不要自己编。
    """
    return ByteWriter().write_int_list([op_type, op_petid1, op_petid2]).to_bytes()


def decode_pvpfight_game_play_result(body: bytes) -> dict:
    """41479 回包（4 字节）：`result`。客户端判 `result > 0` 表示失败。"""
    r = ByteReader(body)
    result = r.read_i32()
    return {"result": result, "ok": result <= 0, "tail": body[r.pos:]}


def _decode_banpick_pet_t(r: ByteReader) -> dict:
    return {
        "pet_id": r.read_u32(),
        "pet_belong_userid": r.read_u32(),
        "pet_state": r.read_u32(),
    }


def _decode_pet_opstatus_t(r: ByteReader) -> dict:
    return {"pet_id": r.read_u32(), "pet_opstatus": r.read_u32()}


def _decode_choose_pet_t(r: ByteReader) -> dict:
    d = {}
    d["pvpuser_id"] = r.read_u32()
    d["pvpuser_hand_seq"] = r.read_u32()
    d["pvpuser_last_opinfo"] = r.read_u32()   # ==2 表示服务端已代我方操作
    d["pvpuser_ban_petids"] = [r.read_u32() for _ in range(BANPICK_PET_IDS)]
    d["pet_opstatus_infos"] = [_decode_pet_opstatus_t(r) for _ in range(PET_OPSTATUS_SLOTS)]
    return d


def decode_pvpfight_game_init_info(body: bytes) -> dict:
    """41478（init）与 41480（turn_over_notify）正文结构**完全相同**。

    顺序：battle_mode → choose_pet_infos[2] → turn_user_id → round_num →
          round_remain_time → optype_type → optype_num → count + count×banpick_pet_t
    单条 choose_pet_t = 80 字节；banpick_pet_t = 12 字节。
    """
    r = ByteReader(body)
    d = {}
    d["battle_mode"] = r.read_u32()
    d["choose_pet_infos"] = [_decode_choose_pet_t(r) for _ in range(CHOOSE_PET_SLOTS)]
    d["turn_user_id"] = r.read_u32()
    d["round_num"] = r.read_u32()
    d["round_remain_time"] = r.read_u32()
    d["optype_type"] = r.read_u32()
    d["optype_num"] = r.read_u32()
    d["optype_name"] = EXPERT_BP_OP_TYPES.get(d["optype_type"], "未知")
    n = r.read_u32()
    d["banpick_pet_infos"] = [_decode_banpick_pet_t(r) for _ in range(n)]
    d["is_expert_mode"] = d["battle_mode"] == EXPERT_BP_BATTLE_MODE
    d["tail"] = body[r.pos:]
    d["parsed_bytes"] = r.pos
    d["complete"] = r.pos == len(body)
    return d


# ---------- 调度 ----------
PEAK_DECODERS = {
    CMD_PEAK_MATCH_NOTIFY: decode_peak_match_notify,
    CMD_PEAK_BAN: decode_peak_ban,
    CMD_PEAK_QUIT_ROOM: decode_peak_quit_room,
    CMD_PEAK_FIRST_OVERTIME: decode_peak_first_overtime,
    CMD_PEAK_PICK_OVERTIME: decode_peak_pick_overtime,
    CMD_PEAK_BAN_OVERTIME: decode_peak_ban_overtime,
    CMD_PVPFIGHT_GAME_INIT_INFO: decode_pvpfight_game_init_info,
    CMD_PVPFIGHT_GAME_TURN_OVER_NOTIFY: decode_pvpfight_game_init_info,
    CMD_PVPFIGHT_GAME_PLAY: decode_pvpfight_game_play_result,
}


def decode(cmd: int, body: bytes):
    """按命令码尝试解码；不认识的命令返回 None（调用方自行处理）。"""
    fn = PEAK_DECODERS.get(cmd)
    return fn(body) if fn else None
