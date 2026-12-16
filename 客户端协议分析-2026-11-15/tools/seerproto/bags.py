"""背包 / 仓库 / 精灵 响应体解码 —— **完整可连续切分**。

依据：
  out\\pet-shape\\背包与他人精灵结构完整字段表.md（task-7，逐字段 + 与旧语料双重交叉验证）
  out\\bag-chain\\结论.md §5

三种精灵记录的长度公式（全都已证实到字段级）：

| 结构 | 长度 | 用在哪 |
|---|---|---|
| `PetInfo`（is_generation=True, is_mark=True） | **342 + 24×effectCount** | 43706 背包、2301 单人详情、41635 无 |
| `PetInfo`（false, false） | **334 + 24×effectCount** | 2503/2504 战斗初始化 |
| `OtherPeoplePetInfo` | **170 定长**（无真正变长项） | 41635 他人/对手精灵 |
| `PetStoragePetInfo`（新） | **28 + 24×effectCount** | 45873 仓库 |
| `PetStoragePetInfo`（旧） | **16** | 45543 旧仓库 |

⚠️ 两侧宽度不对称，容易踩：
  * `PetInfo.effectCount` 是 **u16 大端**（`ReadUnsignedShort`），不是 4 字节
  * `PetStoragePetInfo.effectCount` 是 **int32**
  * `PetInfo` 的 `@104` 有一个**读后丢弃的 BE32**（写侧是 skillNum）——最易漏的一项
  * `PetInfo` 的 5 个技能槽是**恒定 5 条**，不受 skillNum 影响
  * `OtherPeoplePetInfo` 的 `evlist`(6×u8) / `activated_sp_moves`(6) / `mintmarks`(3) 都**没有数量前缀**

自检锚点（解完必须 remaining()==0）：
  PetInfo:      id@0 / name@4..19 / level@36 / catchTime@148 / effectCount@180(u16)
  OtherPeople:  catchTime@0 / useflag@4 / id@8 / level@12 / skinId@166
"""

from __future__ import annotations

from .codec import ByteReader

# ===========================================================================
# 基础小结构
# ===========================================================================
def decode_pet_effect_info(r: ByteReader) -> dict:
    """`PetEffectInfo` —— **净 24 字节**。

    读侧源码（out\\bag-chain\\x-core_model_PetEffectInfo.cs:44-70）：
        itemId    = ReadUnsignedInt()      4
        status    = ReadUnsignedByte()     1
        leftCount = ReadUnsignedByte()     1
        effectID  = ReadUnsignedShort()    2   ← 2 字节大端
        argsCache = ReadBytes(16)          16  ← 先整体读走
        data.position -= 16                    ← 再回退
        num..num8 = 8 × ( ReadUnsignedByte() + ReadUnsignedByte() )   16
    净消耗 = 4+1+1+2+16 = **24**；写侧 GetSaveByteArray 同样写 24。

    16 字节 args 实为 **8 个 LE16**：低位字节 + 高位标志字节，`实际值 = 低 + 高×256`
    （客户端 `checkAdd` 返回 `b2*256`；`b2==0` 时不加，与 LE16 等价）。
    早先有报告算成 20 字节（只数了 6 组、漏了 `num` 也算一组），以本实现为准。
    """
    d = {}
    d["itemId"] = r.read_u32()
    d["status"] = r.read_u8()
    d["leftCount"] = r.read_u8()
    d["effectID"] = r.read_u16()

    vals = []
    pairs = []
    for _ in range(8):
        lo = r.read_u8()
        hi = r.read_u8()
        real = lo + hi * 256 if hi != 0 else lo
        vals.append(real)
        pairs.append({"lo": lo, "hi": hi, "value": real})
    num, num2, num3, num4, num5, num6, num7, num8 = vals
    d["args_8x_le16"] = pairs

    args_all = {}
    if d["status"] == 3:
        args_all[num] = num2
    args_all[num3] = num4
    args_all[num5] = num6
    args_all[num7] = num8
    d["args_all"] = args_all

    tail = [num2, num3, num4, num5, num6, num7, num8]
    if all(x == 0 for x in tail[:5]):
        d["args"] = "%d 0" % num
    else:
        parts = [str(num)]
        for i in range(6, -1, -1):
            if tail[i] > 0:
                parts += [str(x) for x in tail[: i + 1]]
                break
        d["args"] = " ".join(parts)

    # effectID == 171：战队科技特化（前 6 组加成 + 后 2 组各拆 3 个 4bit 等级）
    if d["effectID"] == 171:
        lv = []
        for packed in (num7, num8):
            x = packed
            for _ in range(3):
                lv.append(x % 16)
                x = (x - x % 16) // 16
        d["team_tech_add"] = [num, num2, num3, num4, num5, num6]
        d["team_tech_level"] = lv
    return d


def decode_pet_resistance_info(r: ByteReader) -> dict:
    """`PetResistanceInfo` —— 定长 56 字节 = 14×BE32。位域拆分见报告 §4.2。"""
    return {"raw": [r.read_u32() for _ in range(14)]}


def _decode_5_skill_slots(r: ByteReader) -> list:
    """5 个 `PetSkillInfo(id, pp)`，恒定 5 条 = 40 字节。第 5 槽客户端按规则认成 hideSKill。"""
    return [{"skillId": r.read_u32(), "pp": r.read_u32()} for _ in range(5)]


# ===========================================================================
# PetInfo（43706 背包 / 2301 详情 / 2503 战斗初始化）
# ===========================================================================
PET_INFO_TAIL_LEN = 160


def decode_pet_info(r: ByteReader, is_generation: bool = True, is_mark: bool = True) -> dict:
    """解码一条 `PetInfo`（完整，无残留）。

    `is_generation`/`is_mark` 由调用场景决定：
      43706 / 2301 → 默认 True/True（342 + 24n）
      2503 / 2504  → False/False（334 + 24n）
    """
    start = r.pos
    d = {}
    d["id"] = r.read_u32()                     # @0  精灵目录ID（非实例ID）
    d["name"] = r.read_utf_byte(16)            # @4  定宽 16，遇 0 截断但必消费 16
    if is_generation:
        d["generation"] = r.read_u32()         # @20
    for k in ("dv", "nature", "abilityType", "level", "exp", "lvExp", "nextLvExp",
              "hp", "maxHp", "attack", "defence", "s_a", "s_d", "speed"):
        d[k] = r.read_u32()                    # @24..76
    for k in ("ev_hp", "ev_attack", "ev_defence", "ev_sa", "ev_sd", "ev_sp"):
        d[k] = r.read_u32()                    # @80..100
    d["_discarded_skillNum"] = r.read_u32()     # @104 读后丢弃（写侧 = skillNum）★最易漏
    d["skillSlots"] = _decode_5_skill_slots(r)  # @108 恒 5 条 ×8 = 40
    d["catchTime"] = r.read_u32()               # @148 实例唯一ID（客户端字典键）
    d["catchMap"] = r.read_u32()                # @152
    d["catchRect"] = r.read_u32()               # @156
    d["catchLevel"] = r.read_u32()              # @160
    d["abilityMark"] = r.read_u32()             # @164（旧语料称 engraving slot1）
    d["skillMark"] = r.read_u32()               # @168（slot2）
    d["commonMark"] = r.read_u32()              # @172（slot3）
    if is_mark:
        d["commonMarkActived"] = r.read_u32()   # @176 只有 isMark 才有
    n = r.read_u16()                            # @180 **u16 大端**
    d["effectCount"] = n
    d["effectList"] = [decode_pet_effect_info(r) for _ in range(n)]

    d["resistance"] = decode_pet_resistance_info(r)   # Q +0   56B
    d["skinId"] = r.read_u32()                        # Q +56
    d["assistMoveId"] = r.read_u32()                  # Q +60
    d["abilityValues"] = [r.read_u32() for _ in range(3)]   # Q +64  12B
    for stat in ("hp", "attack", "defence", "s_a", "s_d", "speed"):
        for scope in ("base", "pvp", "pve"):
            d["%s_%s_total" % (stat, scope)] = r.read_i32()  # Q +76  72B
    for scope in ("base", "pvp", "pve"):
        d["%s_curHp" % scope] = r.read_u32()          # Q +148  12B

    d["_bytes"] = r.pos - start
    d["_len_ok"] = d["_bytes"] == (342 if (is_generation and is_mark)
                                   else (342 - (0 if is_generation else 4)
                                         - (0 if is_mark else 4))) + 24 * n
    return d


def decode_backpack_response(body: bytes) -> dict:
    """43706 响应：`BE32 count1 + count1×PetInfo + BE32 count2 + count2×PetInfo`。

    第二段可能缺失（服务端行为；客户端无保护，`validate` 失败返回 0 而不抛异常）。
    """
    r = ByteReader(body)
    groups = []
    for label in ("bag1", "bag2"):
        if r.remaining() < 4:
            break
        n = r.read_u32()
        pets = [decode_pet_info(r) for _ in range(n)]
        groups.append({"which": label, "count": n, "pets": pets})
    return {"groups": groups, "tail": body[r.pos:], "parsed_bytes": r.pos,
            "complete": r.pos == len(body)}


# ===========================================================================
# 仓库
# ===========================================================================
def decode_pet_storage_pet_info(r: ByteReader, is_new: bool = True) -> dict:
    """`PetStoragePetInfo`。

    is_new=True（45873）  ：id, catchTime, posi, level, skinId, fifthSkill,
                            effectCount(**int32**) + effectCount×PetEffectInfo(24B)
    is_new=False（45543） ：id, catchTime, posi, level（16 字节）
    `type` 不是线上字段，由本地 `PetXMLInfo` 推导。
    """
    d = {
        "id": r.read_u32(),
        "catchTime": r.read_u32(),      # ← 精灵实例唯一ID
        "posi": r.read_u32(),
        "level": r.read_u32(),
    }
    if is_new:
        d["skinId"] = r.read_u32()
        d["fifthSkill"] = r.read_u32()
        n = r.read_u32()                # 注意：这里是 int32，不是 u16
        d["effectCount"] = n
        d["effects"] = [decode_pet_effect_info(r) for _ in range(n)]
    return d


def decode_storage_response(body: bytes, is_new: bool = True) -> dict:
    """45873 / 45543 单页响应：`BE32 count + count×记录`。

    45873 一条 = `28 + 24×effectCount`；45543 一条 = 16。
    """
    r = ByteReader(body)
    n = r.read_u32()
    items = [decode_pet_storage_pet_info(r, is_new) for _ in range(n)]
    return {"count": n, "items": items, "tail": body[r.pos:], "parsed_bytes": r.pos,
            "complete": r.pos == len(body)}


# ===========================================================================
# 他人 / 对手精灵（41635）
# ===========================================================================
OTHER_PET_INFO_LEN = 170

OTHER_PET_INFO_FIELDS = [
    "catchTime", "useflag", "id", "level", "dv", "nature", "hp", "maxHp",
    "maxhp_adj", "atk", "atk_adj", "sp_atk", "spatk_adj", "def", "def_adj",
    "sp_def", "spdef_adj", "spd", "spd_adj",
]

# useflag -> 属于哪个背包（客户端 OtherPetInfoManager.cs:80-88 / :153-160）
USEFLAG_BAG = {1: "bag1", 2: "bag1", 7: "bag2"}


def decode_other_pet_info(r: ByteReader) -> dict:
    """`OtherPeoplePetInfo` —— **170 字节定长，没有真正的变长项**。"""
    d = {}
    for k in OTHER_PET_INFO_FIELDS:                 # 19 × BE32 = 76
        d[k] = r.read_u32()
    d["evlist"] = [r.read_u8() for _ in range(6)]   # 6×u8，无前缀
    d["skillCount"] = r.read_u32()                  # 只决定保留几条，不改变长度
    d["skillSlots"] = [{"skillId": r.read_u32(), "pp": r.read_u32()}
                       for _ in range(5)]           # 恒 5 条 = 40B
    d["activated_sp_moves"] = [r.read_u32() for _ in range(6)]   # 无前缀
    d["mintmarks"] = [r.read_u32() for _ in range(3)]            # 无前缀
    d["common_slot_activated"] = r.read_u32()
    d["skinId"] = r.read_u32()
    d["bag"] = USEFLAG_BAG.get(d["useflag"])        # None = 只进全集
    return d


def decode_other_pet_response(body: bytes) -> dict:
    """41635 响应：`BE32 count + BE32(读后丢弃) + count×170`。

    期望总长 = `8 + 170×count`，不满足说明字段表有漏项。
    """
    r = ByteReader(body)
    n = r.read_u32()
    skipped = r.read_u32()
    if len(body) < 8 + OTHER_PET_INFO_LEN * n:
        return {"count": n, "skipped": skipped, "error":
                "正文只有 %d 字节，期望 %d（8 + 170×%d）——字段表可能有漏项"
                % (len(body), 8 + OTHER_PET_INFO_LEN * n, n)}
    pets = [decode_other_pet_info(r) for _ in range(n)]
    return {"count": n, "skipped": skipped, "pets": pets,
            "tail": body[r.pos:], "parsed_bytes": r.pos,
            "complete": r.pos == len(body)}


# ===========================================================================
# 其它
# ===========================================================================
def decode_pet_list_info(r: ByteReader) -> dict:
    """收藏精灵列表条目：id / isBright / catchTime。"""
    return {"id": r.read_u32(), "isBright": r.read_u32(), "catchTime": r.read_u32()}


def decode_love_pet_list_response(body: bytes) -> dict:
    r = ByteReader(body)
    n = r.read_u32()
    return {"count": n, "items": [decode_pet_list_info(r) for _ in range(n)],
            "tail": body[r.pos:], "complete": r.pos == len(body)}


def decode_pet_take_out_info(body: bytes) -> dict:
    """2304 放生/移动的响应：homeEnergy / firstPetTime / flag，flag!=0 时再跟一条 PetInfo。"""
    r = ByteReader(body)
    d = {"homeEnergy": r.read_u32(), "firstPetTime": r.read_u32(), "flag": r.read_u32()}
    if d["flag"] != 0 and r.remaining() >= 342:
        d["pet"] = decode_pet_info(r)
    return d


def decode_peak_banpick_pets(body: bytes) -> dict:
    """巅峰 BP 通知里的对手精灵快照（`PeakJihadBanPickData`）。

    ⚠️ 与 41635 不同：这里**只有 id + catchTime**（每只 2×BE32），没有属性。
       要拿对手完整属性（做 BP 建议需要）必须另按 userID 调 41635。
       见 out\\pet-shape\\背包与他人精灵结构完整字段表.md §7。
    """
    r = ByteReader(body)
    n = r.read_u32()
    return {"count": n,
            "pets": [{"id": r.read_u32(), "catchTime": r.read_u32()} for _ in range(n)],
            "tail": body[r.pos:], "complete": r.pos == len(body)}


# ===========================================================================
# 9675 特殊精灵信息（实抓验证：请求无参，响应 108 字节 = 27 个 BE32）
# ===========================================================================
SPECIAL_PETS_HEAD_INTS = 1 + 13 + 8   # 客户端先读死这么多，再读 count 个


def decode_special_pets_response(body: bytes) -> dict:
    """`9675 GET_SPECIAL_PETS_INFO` 响应。

    客户端结构（`PetManager.updateSpecialPetsInfo`）：
      固定 1 + 13 + 8 = 22 个 BE32 分装进 s_SpecialPetsInfo[0..2]，
      然后再读一个 count，跟 count 个 BE32（过滤 >0 的进 [3]）。
    本账号实测：108 字节 = 27 个 int = 22 + count(5)。
    """
    r = ByteReader(body)
    n_ints = len(body) // 4
    head = [r.read_u32() for _ in range(min(SPECIAL_PETS_HEAD_INTS, n_ints))]
    d = {"head": head, "total_ints": n_ints}
    if r.remaining() >= 4:
        n = r.read_u32()
        d["count"] = n
        d["values"] = [r.read_u32() for _ in range(n)]
    else:
        d["count"] = 0
        d["values"] = []
    d["tail"] = body[r.pos:]
    d["complete"] = r.pos == len(body)
    return d


# ===========================================================================
# 41921 阵容/队伍查询（实抓验证：1816 字节 = 8 + 4×452）
# ===========================================================================
LINEUP_NICK_LEN = 64
LINEUP_DETAIL_SLOTS = 12
LINEUP_EQUIP_SLOTS = 5
LINEUP_KEY_LEN = 128
LINEUP_INFO_LEN = (4 + LINEUP_NICK_LEN + LINEUP_DETAIL_SLOTS * 8
                   + LINEUP_EQUIP_SLOTS * 4 + 4 + LINEUP_KEY_LEN * 2 + 4 + 4)   # = 452


def decode_lineup_pet_detail_t(r: ByteReader) -> dict:
    return {"catchtime": r.read_u32(), "subhpflag": r.read_u32()}


def decode_lineup_pet_info_t(r: ByteReader) -> dict:
    d = {"lineup_id": r.read_u32(),
         "lineup_nick": r.read_utf_byte(LINEUP_NICK_LEN),
         "lineup_pet_details": [decode_lineup_pet_detail_t(r)
                                for _ in range(LINEUP_DETAIL_SLOTS)],
         "equip_id": [r.read_u32() for _ in range(LINEUP_EQUIP_SLOTS)],
         "title": r.read_u32(),
         "lineup_key": r.read_utf_byte(LINEUP_KEY_LEN),
         "create_key": r.read_utf_byte(LINEUP_KEY_LEN)}
    d["share_time"] = r.read_u32()
    d["create_time"] = r.read_u32()
    return d


def decode_lineup_response(body: bytes) -> dict:
    """`41921` 响应：`lineup_id(u32) + count(u32) + count×lineup_pet_info_t`。

    每条固定 **452 字节** ⇒ 期望正文长度 `8 + 452×count`。
    """
    r = ByteReader(body)
    lineup_id = r.read_u32()
    n = r.read_u32()
    if len(body) < 8 + LINEUP_INFO_LEN * n:
        return {"lineup_id": lineup_id, "count": n, "error":
                "正文 %d 字节，期望 %d（8 + 452×%d）" % (len(body), 8 + LINEUP_INFO_LEN * n, n)}
    lineups = [decode_lineup_pet_info_t(r) for _ in range(n)]
    return {"lineup_id": lineup_id, "count": n, "lineups": lineups,
            "tail": body[r.pos:], "complete": r.pos == len(body)}
