"""KTool「服务器多值」查询编解码。

依据：out\\login-chain\\登录链路与多值查询分析.md（Q4，已证实）

客户端不靠回调维护 BP/玩家数值状态，而是**轮询多值**：

    KTool.getMultiValueAsync(int[] ids)        -> GET_MULTI_FOREVER    = 46046 (0x00B3DE)
    KTool.getMultiValueByDBAsync(int[] ids)    -> GET_MULTI_FOREVER_BY_DB = 46057 (0x00B3E9)
    KTool.getPlayerInfoValueAsync(int[] ids)   -> GAME_GET_PLAYER_INFO = 41206 (0x00A0F6)
    KTool.getBitSetAsync(int[] ids)            -> 42023
    getOnlineUsersForeverOrDailyValAsync       -> USER_FOREVER_VALUE   = 40002

正文编码（不是 cs_proto，是手搓 ByteArray）：
    请求 = BE32 个数 + 个数 × BE32 ID            （4 + 4n 字节）
    响应 = BE32 个数 + 个数 × BE32 值（有符号读）  （4 + 4n 字节）
结果码在 17 字节头的 @13，正文里没有结果码前缀。

坑（照抄客户端行为）：
  * `getInfoByCommomd` 的回调**不检查 IsSuccess** —— 服务端 result>1000 时成功回调不触发，
    工具必须自加超时。
  * 同一个 cmdID 串行，在途超过 6 秒才放行。
  * 空数组不发包。
"""

from __future__ import annotations

from .codec import ByteReader, ByteWriter

CMD_GET_MULTI_FOREVER = 46046        # 0x00B3DE
CMD_GET_MULTI_FOREVER_BY_DB = 46057  # 0x00B3E9
CMD_GAME_GET_PLAYER_INFO = 41206     # 0x00A0F6
CMD_GET_BIT_SET = 42023              # 0x00A427
CMD_USER_FOREVER_VALUE = 40002       # 0x009C42

REPLY_TIMEOUT_S = 6


def encode_id_query(ids) -> bytes:
    """请求正文：BE32 个数 + n×BE32 ID。空数组按客户端行为应直接不发包。"""
    ids = list(ids)
    if not ids:
        raise ValueError("客户端对空数组不发包（KTool 里有 length>0 判断）")
    w = ByteWriter()
    w.write_u32(len(ids))
    for v in ids:
        w.write_i32(v)
    return w.to_bytes()


# 两个查询的正文格式相同，给出语义化别名
encode_multi_value_query = encode_id_query
encode_player_info_query = encode_id_query
encode_bit_set_query = encode_id_query


def decode_value_response(body: bytes) -> dict:
    """响应正文：BE32 个数 + n×BE32 值（客户端用 ReadSignedInt 读）。"""
    r = ByteReader(body)
    n = r.read_u32()
    values = [r.read_i32() for _ in range(n)]
    return {
        "count": n,
        "values": values,
        "tail": body[r.pos:],
        "parsed_bytes": r.pos,
    }


decode_multi_value_response = decode_value_response
decode_player_info_response = decode_value_response


# ---------------------------------------------------------------------------
# 巅峰 BP 状态用的多值 ID（out\\peakjihad\\巅峰之战BP链路分析.md §4.3）
# ---------------------------------------------------------------------------

# KTool.getMultiValueAsync({...}) -> PeakBPData.SetValues()
PEAK_MULTI_VALUE_IDS = {
    3306: "curType",            # PeakJihadType
    3307: "curStep",            # PeakJihadStep
    3308: "rivalUserID",
    3309: "rivalisdisableMy",   # 是否已被对方禁过
    3310: "canEnemyPlayPetNum",
    3311: "canPlayPetNum",
    3319: "积分（SetValues 未使用）",
    3323: "bpStartTime",
}

# KTool.getPlayerInfoValueAsync({...}) -> PeakBPData.SetPlayerInfos()
PEAK_PLAYER_INFO_IDS = {
    11: "我方被禁 #1 catchTime",
    12: "我方被禁 #2 catchTime",
    13: "我方被禁 #3 catchTime",
    14: "我方首发 catchTime",
    15: "我方出战 #1 catchTime",
    16: "我方出战 #2 catchTime",
    17: "我方出战 #3 catchTime",
    18: "我方出战 #4 catchTime",
    19: "我方出战 #5 catchTime",
    71: "我禁对方 #1 catchTime",
    72: "我禁对方 #2 catchTime",
    73: "我禁对方 #3 catchTime",
    1045: "BP 步骤时间",
    1046: "（未在报告中定名）",
}


def peak_state_query_ids() -> list:
    """一次取全 BP 状态所需的两个 ID 列表。"""
    return sorted(PEAK_MULTI_VALUE_IDS), sorted(PEAK_PLAYER_INFO_IDS)


def peak_state_from_values(multi_values, player_values) -> dict:
    """把两组值按 ID 顺序还原成可读的 BP 状态（顺序与 ID 列表一致）。"""
    def pack(ids, values):
        return {i: v for i, v in zip(ids, values)}

    return {
        "multi": pack(sorted(PEAK_MULTI_VALUE_IDS), multi_values),
        "player": pack(sorted(PEAK_PLAYER_INFO_IDS), player_values),
    }
