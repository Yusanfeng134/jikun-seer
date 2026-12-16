"""战斗内消息编解码（2505 结算 / 2506 结束 / 2407 换宠 / 2406 道具 / 2595 buff）。

依据：out\\battle-state\\战斗结算与状态字段表.md（task-6，含逐字段表与证据行号）

⚠️ 本文件是唯一**读取侧会出现 1/2 字节字段**的地方。
   写入侧 `SerializeUtils.SerializeBinary` 把 short/byte 都写成 4 字节，但读取侧是手写
   `ReadUnsignedByte()`(1B) / `ReadUnsignedShort()`(2B) / `ReadSignedShort()`(2B)。
   按 4 字节硬解 2407/2505 会立刻错位。

⚠️ 所有结构都是"读到底"，任何一处长度偏差会连锁错位。先用 len(body) 与解析出的
   parsed_bytes 对账，不等就说明字段表还有缺口 —— 不要静默接受。
"""

from __future__ import annotations

from .codec import ByteReader

# ---- 命令码 ----
CMD_NOTE_READY_TO_FIGHT = 2503
CMD_NOTE_START_FIGHT = 2504
CMD_NOTE_USE_SKILL = 2505
CMD_FIGHT_OVER = 2506
CMD_NOTE_BATTLE_BUFF = 2595
CMD_CHANGE_PET = 2407
CMD_USE_PET_ITEM = 2406
CMD_RECONNECT_FIGHT_INFO = 11012   # 与 2504 同构

# ---- FightOverInfo.reason 语义（已证实，PVP 语境） ----
FIGHT_REASON_NAMES = {
    1: "对方中途退出",
    2: "操作超时",
    3: "平局",
    4: "系统错误",
    5: "逃跑",
    6: "捕捉成功报告(PVE 变体)",
    7: "切磋结束",
    8: "认输",
    9: "其它结束",
}

# ---- AttackValue.effectCode -> 名称 ----
FIGHT_EFFECT_NAMES = {1: "无效", 2: "微弱", 3: "克制"}

# ---- AttackValue.specailArr 已知下标 ----
SPECIAL_IDX_ALIVE_SLOTS = range(0, 5)      # [0..4] 增益/复活精灵槽位标记
SPECIAL_IDX_HAS_EXTRA_ATTACK = 10          # ==1 时本段后紧跟一段追加 AttackValue
SPECIAL_IDX_EXTRA_ATTACK_LOSTHP = 11       # 追加攻击伤害
SPECIAL_IDX_CHANGE_VALUE = 13


# ===========================================================================
# 小结构
# ===========================================================================
def _decode_fight_sign_info(r: ByteReader) -> dict:
    """FightSignInfo（8 字节）：id=bit0..15 / lvNum=bit16..23 / roundNum=bit24..31，再跟 spValue。"""
    packed = r.read_i32() & 0xFFFFFFFF
    return {
        "id": packed & 0xFFFF,
        "lvNum": (packed >> 16) & 0xFF,
        "roundNum": (packed >> 24) & 0xFF,
        "spValue": r.read_i32(),
    }


def _decode_attack_value_change_hp_info(r: ByteReader) -> dict:
    """AttackValueChangeHPInfo：6×BE32 + 1B 印记数 + n×(2B id + 1B layers)。"""
    d = {
        "id": r.read_u32(),            # = catchTime
        "hp": r.read_u32(),
        "maxhp": r.read_u32(),
        "isLock": r.read_u32(),
        "chujueNumber": r.read_u32(),
        "chujueRound": r.read_u32(),
    }
    n = r.read_u8()
    d["imprints"] = [{"id": r.read_i16(), "layers": r.read_u8()} for _ in range(n)]
    return d


def _decode_pet_resistance_info(r: ByteReader) -> dict:
    """抗性 56 字节 = 14×BE32。位域拆分见报告 §1.2。"""
    raw = [r.read_u32() for _ in range(14)]
    return {"raw": raw}


# ===========================================================================
# AttackValue（2505 的核心，53 项逐字段）
# ===========================================================================
def decode_attack_value(r: ByteReader) -> dict:
    """按客户端 AttackValue.SetData 的读取顺序解码一段出手结算。"""
    d = {}
    d["userID"] = r.read_i32()
    d["skillID"] = r.read_i32()
    d["round"] = r.read_i32()
    d["petcatchtime"] = r.read_i32()
    d["effectCode"] = r.read_i32()
    d["effectName"] = FIGHT_EFFECT_NAMES.get(d["effectCode"], "")
    d["atkTimes"] = r.read_i32()          # 0 = Miss
    d["lostHP"] = r.read_i32()
    d["realHurtHp"] = r.read_i32()
    d["gainHP"] = r.read_i32()
    d["remainHp"] = r.read_i32()          # 结算后出手方绝对 HP（权威血量来源）
    d["maxHp"] = r.read_i32()             # 读到了但消费方未找到，语义未证实
    d["state"] = r.read_i32()
    d["petStatus"] = r.read_i32()

    n = r.read_i32()
    d["skillList"] = [{"skillId": r.read_i32(), "pp": r.read_i32()} for _ in range(n)]

    d["isCrit"] = r.read_i32()
    n = r.read_u8()
    d["statusList"] = [r.read_u8() for _ in range(n)]

    n = r.read_i32()
    d["specailArr"] = [r.read_i32() for _ in range(n)]

    n = r.read_i32()
    d["sideEffects"] = [
        {"type": r.read_i32(), "id": r.read_i32(), "parm": r.read_i32()} for _ in range(n)
    ]

    d["battleLv"] = r.read_i32()
    d["changeBitset"] = r.read_i32()
    d["priority"] = r.read_i32()

    n = r.read_u32()
    d["immunizationStates"] = [
        ((r.read_i32() & 0xF) in (1, 9)) for _ in range(n)
    ]

    n = r.read_i32()
    d["changehps"] = [_decode_attack_value_change_hp_info(r) for _ in range(n)]

    d["requireSwitchCatchTime"] = r.read_i32()
    d["maxHpSelf"] = r.read_i32()
    d["maxHpOther"] = r.read_i32()
    d["secretLaw"] = r.read_i32()

    n = r.read_i32()
    d["skillRunawayMarks"] = [r.read_i32() for _ in range(n)]

    d["myFieldId"] = r.read_u16()
    d["myFieldRounds"] = r.read_u8()
    d["neturalFieldId"] = r.read_u16()
    d["neturalFieldRounds"] = r.read_u8()
    n = r.read_u8()
    d["imprintList"] = [{"id": r.read_i16(), "layers": r.read_u8()} for _ in range(n)]

    n = r.read_i32()
    d["signInfo"] = [_decode_fight_sign_info(r) for _ in range(n)]

    d["lockedSkillArr"] = [r.read_i32() for _ in range(5)]

    n = r.read_i32()
    d["skillResult"] = [r.read_i32() for _ in range(n)]

    d["zhuijiId"] = r.read_i32()
    d["zhuijiHurt"] = r.read_i32()
    d["btl_elemtype"] = r.read_u32()
    d["transform_id"] = r.read_u32()
    d["restraint_ratio"] = r.read_u32()      # 10000 = 1x
    d["restraint_type"] = r.read_u32()
    d["display_move_ids"] = [r.read_u32() for _ in range(5)]
    d["_end_pos"] = r.pos
    return d


def decode_use_skill_info(body: bytes) -> dict:
    """2505 正文：firstAttackInfo -> secondAttackInfo [, extra segments]。

    顶层**没有 round**；round 在每段 AttackValue 的第 3 个字段。
    若某段 `specailArr[10] == 1`，该段之后紧跟一段完整的追加 AttackValue。
    """
    r = ByteReader(body)
    segments = []
    for label in ("first", "second"):
        av = decode_attack_value(r)
        av["_role"] = label
        segments.append(av)
        if len(av["specailArr"]) > SPECIAL_IDX_HAS_EXTRA_ATTACK \
                and av["specailArr"][SPECIAL_IDX_HAS_EXTRA_ATTACK] == 1:
            extra = decode_attack_value(r)
            extra["_role"] = label + "_extraAttack"
            segments.append(extra)
    return {
        "segments": segments,
        "round": segments[0]["round"] if segments else None,
        "tail": body[r.pos:],
        "parsed_bytes": r.pos,
        "complete": r.pos == len(body),
    }


# ===========================================================================
# 2506 FIGHT_OVER
# ===========================================================================
FIGHT_OVER_BODY_LEN = 57   # 1 + 14×4；+17 头 = 74，与既有语料"74 字节"吻合


def decode_fight_over(body: bytes) -> dict:
    """FightOverInfo（57 字节定长）。

    胜负判定：`winnerID == 自己的 actorID` → 胜。**不要用 type 判结果**（全程序集无读取者）。
    """
    if len(body) < FIGHT_OVER_BODY_LEN:
        return {
            "length_ok": False,
            "body_len": len(body),
            "error": "正文只有 %d 字节，FightOverInfo 需要 %d 字节"
                     % (len(body), FIGHT_OVER_BODY_LEN),
        }
    r = ByteReader(body)
    d = {
        "type": r.read_u8(),                  # 语义未找到，不要依赖
        "reason": r.read_i32(),
        "winnerID": r.read_i32(),
        "isCanSave": r.read_i32(),
        "twoTimes": r.read_i32(),
        "threeTimes": r.read_i32(),
        "autoFightTimes": r.read_i32(),
        "btlDetectTimes": r.read_i32(),
        "energyTimes": r.read_i32(),
        "learnTimes": r.read_i32(),
        "deltaTopLv": r.read_i32(),
        "daltaTopHonour": r.read_i32(),
        "maxH": r.read_i32(),
        "totalH": r.read_i32(),
        "roundNum": r.read_i32(),
    }
    d["reasonName"] = FIGHT_REASON_NAMES.get(d["reason"], "未知(%d)" % d["reason"])
    d["body_len"] = len(body)
    d["length_ok"] = len(body) == FIGHT_OVER_BODY_LEN
    return d


def fight_over_winner(info: dict, self_actor_id: int) -> bool | None:
    """复刻客户端 FightOverController.onFightOver 的胜负判定。

    返回 True=胜 / False=负 / None=不参与胜负判定（切磋、reason==0 等边界见报告 §4.4）。
    """
    if info.get("reason") == 7:      # 切磋不判胜负
        return None
    return info.get("winnerID") == self_actor_id


# ===========================================================================
# 2407 CHANGE_PET 下行（ChangePetInfo）
# ===========================================================================
def decode_change_pet_info(body: bytes) -> dict:
    """ChangePetInfo.SetData 全字段（注意其中含 2 字节 / 1 字节字段）。"""
    r = ByteReader(body)
    d = {
        "userID": r.read_i32(),      # ==0 表示 NPC 换宠
        "petID": r.read_i32(),
        "catchTime": r.read_i32(),
        "petName": r.read_utf_byte(16),
        "level": r.read_i32(),
        "hp": r.read_i32(),          # 换上的精灵绝对 HP
        "maxHp": r.read_i32(),
    }
    n = r.read_i32()
    d["skillList"] = [{"skillId": r.read_i32(), "pp": r.read_i32()} for _ in range(n)]
    d["resistance"] = _decode_pet_resistance_info(r)
    d["skinId"] = r.read_i32()

    n = r.read_i32()
    d["changehps"] = [_decode_attack_value_change_hp_info(r) for _ in range(n)]

    d["xinHp"] = r.read_i32()
    d["xinMaxHp"] = r.read_i32()
    d["isChangeFace"] = r.read_i32()

    n = r.read_i32()
    d["skillRunawayMarks"] = [r.read_i32() for _ in range(n)]

    for k in ("holyAndEvilThoughts", "shengjian2022", "chujue2022",
              "yinji2022", "suliSxmz", "mulingBuff"):
        d[k] = r.read_i32()

    d["myFieldId"] = r.read_u16()
    d["myFieldRounds"] = r.read_u8()
    d["neturalFieldId"] = r.read_u16()
    d["neturalFieldRounds"] = r.read_u8()
    n = r.read_u8()
    d["imprintList"] = [{"id": r.read_i16(), "layers": r.read_u8()} for _ in range(n)]

    n = r.read_u32()
    d["signInfo"] = [_decode_fight_sign_info(r) for _ in range(n)]

    d["lockedSkillArr"] = [r.read_i32() for _ in range(5)]
    d["commonChangeFaceValue"] = r.read_u32()
    d["btl_elemtype"] = r.read_u32()
    d["display_move_ids"] = [r.read_u32() for _ in range(5)]
    d["tail"] = body[r.pos:]
    d["parsed_bytes"] = r.pos
    d["complete"] = r.pos == len(body)
    return d


# ===========================================================================
# 2406 USE_PET_ITEM 下行（UsePetItemInfo，20 字节）
# ===========================================================================
def decode_use_pet_item_info(body: bytes) -> dict:
    r = ByteReader(body)
    d = {
        "userID": r.read_u32(),
        "itemID": r.read_u32(),
        "userHP": r.read_u32(),      # 使用后绝对 HP
        "changeHp": r.read_i32(),
        "round": r.read_i32(),       # 与 roundTimes 比较决定立即生效还是排队
    }
    d["length_ok"] = len(body) == 20
    return d


# ===========================================================================
# 2406 USE_PET_ITEM 上行（客户端请求，正文 12 字节）
#   实例ID(BE32) + 道具ID(BE32) + 固定0(BE32)
#   注意：与 S2C 通知（20 字节）不是同一个结构，别混用。
# ===========================================================================
def encode_item_request(instance_id: int, item_id: int) -> bytes:
    return (int(instance_id).to_bytes(4, "big")
            + int(item_id).to_bytes(4, "big")
            + (0).to_bytes(4, "big"))


def decode_item_request(body: bytes) -> dict:
    r = ByteReader(body)
    d = {"instanceID": r.read_u32(), "itemID": r.read_u32(), "reserved": r.read_u32()}
    d["length_ok"] = len(body) == 12
    return d


# ===========================================================================
# 2595 NOTE_BATTLE_BUFF 下行（回合 buff 快照）
# 结构来源：out\battle-state\战斗结算与状态字段表.md §4.5
#   [BE32 turn][BE32 n] + n × BattleStageInfo
#   BattleStageInfo = stageId + BattlePlayerInfo × 2
#   BattlePlayerInfo = playerId, catchTime, commonShield, constantShield,
#                      c1+u8[], c2×12(能力等级), c3×BattleBuffInfo,
#                      c4×BattleYinJiInfo, c5×8(飘字)
# ===========================================================================
STAGE_ID_NAMES = {
    1: "BeforeFirst", 2: "BeforeDoBattle",
    101: "BeforeFirstAttack", 104: "BeforeFirstDoBattleEnd",
    201: "BeforeSecondAttack", 204: "BeforeSecondDoBattleEnd",
    102: "First_102(guess)", 103: "First_103(guess)",
    202: "Second_202(guess)", 203: "Second_203(guess)",
    1001: "BeforeDefeatCheck", 1002: "BeforeTurnOver",
    2000: "OnStage", 2001: "OnSwitch",
}


class _BadLoop(Exception):
    pass


def _take(r, count: int, what: str, max_count: int = 100):
    if count < 0 or count > max_count:
        raise _BadLoop("%s 数量异常: %d" % (what, count))
    return count


def _decode_battle_buff_info(r) -> dict:
    d = {
        "id": r.read_u32(), "spType": r.read_u32(), "uniqId": r.read_u32(),
        "sourceType": r.read_u32(), "sourceId": r.read_u32(),
        "commonNum": r.read_u32(), "extraNum": r.read_u32(),
    }
    n = _take(r, r.read_u32(), "buff.data")
    d["data"] = [r.read_u32() for _ in range(n)]
    return d


def _decode_battle_yinji_info(r) -> dict:
    d = {"id": r.read_u32()}
    d["_reserved"] = [r.read_u32() for _ in range(3)]
    d["sourceId"] = r.read_u32()
    d["commonNum"] = r.read_u32()
    d["extraNum"] = r.read_u32()
    n = _take(r, r.read_u32(), "yinji.data")
    d["data"] = [r.read_u32() for _ in range(n)]
    return d


def _decode_battle_player_info(r) -> dict:
    d = {
        "playerId": r.read_u32(),
        "catchTime": r.read_u32(),
        "commonShield": r.read_u32(),
        "constantShield": r.read_u32(),
    }
    c1 = _take(r, r.read_u32(), "petStatusInfo")
    d["petStatusInfo"] = [r.read_u8() for _ in range(c1)]
    c2 = _take(r, r.read_u32(), "battleLvInfos")
    d["battleLvInfos"] = [{"effectType": r.read_u32(), "effectId": r.read_u32(),
                           "argValue": r.read_u32()} for _ in range(c2)]
    c3 = _take(r, r.read_u32(), "battleBuffInfos")
    d["battleBuffInfos"] = [_decode_battle_buff_info(r) for _ in range(c3)]
    c4 = _take(r, r.read_u32(), "battleYinJiInfos")
    d["battleYinJiInfos"] = [_decode_battle_yinji_info(r) for _ in range(c4)]
    c5 = _take(r, r.read_u32(), "battleFloatTextInfos")
    d["battleFloatTextInfos"] = [{"id": r.read_u32(), "type": r.read_u32()}
                                 for _ in range(c5)]
    return d


def decode_battle_stage_info(body: bytes) -> dict:
    """2595：回合 buff 快照。含双方护盾/异常状态/能力等级/buff/印记/飘字（**不含 HP**）。"""
    r = ByteReader(body)
    d = {"turn": r.read_i32(), "count": r.read_i32(), "stages": []}
    try:
        for _ in range(_take(r, d["count"], "stageInfo")):
            sid = r.read_i32()
            d["stages"].append({
                "stageId": sid,
                "stageName": STAGE_ID_NAMES.get(sid, "?"),
                "p1": _decode_battle_player_info(r),
                "p2": _decode_battle_player_info(r),
            })
    except _BadLoop as e:
        d["error"] = str(e)
    d["parsed_bytes"] = r.pos
    d["complete"] = r.pos == len(body)
    d["tail"] = body[r.pos:]
    return d


# ===========================================================================
# 分发
# ===========================================================================
BATTLE_DECODERS = {
    CMD_NOTE_USE_SKILL: decode_use_skill_info,
    CMD_FIGHT_OVER: decode_fight_over,
    CMD_CHANGE_PET: decode_change_pet_info,
    CMD_USE_PET_ITEM: decode_use_pet_item_info,   # S2C 通知（20B）
    "item_request": decode_item_request,          # C2S 请求（12B）
    2595: decode_battle_stage_info,
}


def decode(cmd: int, body: bytes):
    fn = BATTLE_DECODERS.get(cmd)
    return fn(body) if fn else None



# ===========================================================================
# 2595 的可读摘要（给决策/展示用）
# ===========================================================================
ABILITY_NAMES = {1: "攻击", 2: "防御", 3: "特攻", 4: "特防", 5: "速度", 6: "命中"}


def _effect_name(eid: int) -> str:
    pm = None
    try:
        import sys as _sys
        import os as _os
        _tools = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
        _report = _os.path.join(_tools, "report")
        if _report not in _sys.path:
            _sys.path.insert(0, _report)
        import petmeta as pm
    except Exception:                                   # noqa: BLE001
        pm = None
    if pm is None:
        return "buff#%d" % eid
    try:
        return pm.effect_name(eid)
    except Exception:                                   # noqa: BLE001
        return "buff#%d" % eid


def summarize_player(p: dict) -> dict:
    lv = {}
    for item in p["battleLvInfos"]:
        name = ABILITY_NAMES.get(item["effectId"], "effect%d" % item["effectId"])
        lv[name] = item["argValue"]
    active = [x for x in p["petStatusInfo"] if x]
    return {
        "playerId": p["playerId"],
        "catchTime": p["catchTime"],
        "shield": p["commonShield"],
        "constantShield": p["constantShield"],
        "statusActive": active,
        "abilityLv": lv,
        "buffs": [{"id": b["id"], "name": _effect_name(b["id"]),
                   "sourceId": b["sourceId"], "commonNum": b["commonNum"]}
                  for b in p["battleBuffInfos"]],
        "yinji": [y["id"] for y in p["battleYinJiInfos"]],
    }


def summarize_stage_info(body: bytes) -> dict:
    """2595 → 可读状态：每回合每个阶段的双方护盾/异常/能力等级/buff名/印记。"""
    d = decode_battle_stage_info(body)
    out = {"turn": d["turn"], "count": d["count"], "complete": d["complete"],
           "stages": []}
    for st in d.get("stages", []):
        out["stages"].append({
            "stageId": st["stageId"], "stageName": st["stageName"],
            "p1": summarize_player(st["p1"]),
            "p2": summarize_player(st["p2"]),
        })
    return out
