"""回归测试：用既有语料里的真实模板验证封包结论是否自洽。

运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_templates.py

测试数据来源：out\\legacy\\命令码总表.json（由语料抽取，含 14 条真实 hex 模板）。
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))   # tools/

from seerproto import commands, framing, header as H  # noqa: E402
from seerproto import bags, peak  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  PASS  %s" % name)
    else:
        print("  FAIL  %s   %s" % (name, detail))
        FAILS.append(name)


# ---- 真实模板（来自插件层语料）。第三项是"该模板是否含完整正文"：
#      语料里多数模板只给了 17 字节头（正文被省略），这类只能验证"切不出帧 = 等更多数据"。
TEMPLATES = [
    # (hex, 期望命令码, 说明, 是否含完整正文)
    ("00000011000000AABA0000000000000000", 43706, "获取背包(17字节头, 无正文)", True),
    ("00000019310000B1E70000000000000000", 45543, "仓库查询旧协议(声明25, 正文省略)", False),
    ("0000001500000008FD0000000000000000", 2301, "单只详情(声明21, 正文省略)", False),
    ("0000001931000009000000000000000000", 2304, "放生/移动(声明25, 正文省略)", False),
    ("00000011310000AABA369FDE660000023D", 43706, "获取背包(带 userID 与校验字)", True),
    ("0000001931000009160000000000000308", 2326, "出战道具(声明25, 正文省略)", False),
    ("00000019000000A0E1000000000000000000009C410000FFFF", 41185, "补充命令(完整25字节)", True),
    ("0000001531000009040000000000000000", 2308, "PET_DEFAULT(声明21, 正文省略)", False),
    ("000000253100000908376CB0E70000037A", 2312, "技能切换(声明37, 正文省略)", False),
]

# 组装后的完整 25 字节仓库请求：正文应为 int[2]{0, 999}
WAREHOUSE_ASSEMBLED = "00000019310000b1e7000000000000000000000000000003e7"


def test_framing():
    print("\n[1] 帧重组：完整模板切 1 帧；正文省略的模板必须'等更多数据'")
    for hx, want_cmd, desc, complete in TEMPLATES:
        raw = bytes.fromhex(hx)
        frames = list(framing.iter_frames(raw))
        if not complete:
            check(desc + " 暂时切不出帧", len(frames) == 0,
                  "实际 %d 帧（应因数据不足返回）" % len(frames))
            # 用补零把正文补齐后应能切出 1 帧
            pad = int.from_bytes(raw[:4], "big") - len(raw)
            padded = raw + b"\x00" * pad
            frames2 = list(framing.iter_frames(padded))
            check(desc + " 补齐正文后切成 1 帧", len(frames2) == 1,
                  "实际 %d 帧" % len(frames2))
            if frames2:
                check(desc + " 补齐后命令码", frames2[0].header.cmd == want_cmd,
                      "期望 %d 实际 %d" % (want_cmd, frames2[0].header.cmd))
                check(desc + " 补齐后正文长度", len(frames2[0].body) == pad,
                      "%d vs %d" % (len(frames2[0].body), pad))
            continue
        ok = len(frames) == 1
        check(desc + " 切成 1 帧", ok, "实际 %d 帧" % len(frames))
        if not ok:
            continue
        f = frames[0]
        check(desc + " 声明长度==实际长度",
              f.header.length == len(raw),
              "声明 %d / 实际 %d" % (f.header.length, len(raw)))
        check(desc + " 命令码", f.header.cmd == want_cmd,
              "期望 %d 实际 %d" % (want_cmd, f.header.cmd))
        check(desc + " 正文长度==声明-17",
              len(f.body) == f.header.length - H.HEAD_LEN,
              "%d vs %d" % (len(f.body), f.header.length - H.HEAD_LEN))


def test_cmd_names():
    print("\n[2] 命令码 -> 常量名")
    expect = {
        43706: "GET_PET_INFO_BY_ONCE",
        45543: None,                       # 无命名常量（客户端用字面量）
        2301: "GET_PET_INFO",
        2304: "PET_RELEASE",
        2326: "USE_PET_ITEM_OUT_OF_FIGHT",
        2308: "PET_DEFAULT",
        2312: "PET_SKILL_SWICTH",
        45143: "PEAK_BAN",
        45144: "PEAK_BP",
        2405: "USE_SKILL",
        2407: "CHANGE_PET",
        2505: "NOTE_USE_SKILL",
        45873: "QUERT_PET_STORAGE",
        41467: "PET_SWAP_STROAGE_BAG",
    }
    for cmd, name in expect.items():
        got = commands.name_of(cmd)
        check("命令 %d -> %s" % (cmd, name), got == name, "实际 %r" % got)


def test_header_roundtrip():
    print("\n[3] 头编解码往返")
    for cmd, uid, blen in [(43706, 0, 0), (45543, 0x369FDE66, 8), (2405, 0x376CB0E7, 4)]:
        pkt = H.encode_header(cmd, uid, blen, 0) + b"\x00" * blen
        check("长度字段 %d" % len(pkt), int.from_bytes(pkt[:4], "big") == len(pkt))
        check("版本字节 0x31", pkt[4] == 0x31, "实际 0x%02X" % pkt[4])
        h = H.decode_header(pkt)
        check("往返 cmd/user", (h.cmd, h.user_id) == (cmd, uid))
        check("往返 body_len", h.body_len == blen, "%d vs %d" % (h.body_len, blen))


def test_warehouse_body():
    print("\n[4] 仓库请求正文 int[2]{cur, cur+999}")
    f = list(framing.iter_frames(bytes.fromhex(WAREHOUSE_ASSEMBLED)))[0]
    check("正文 8 字节", len(f.body) == 8, "实际 %d" % len(f.body))
    from seerproto.codec import ByteReader
    r = ByteReader(f.body)
    lo, hi = r.read_i32(), r.read_i32()
    check("正文 == {0, 999}", (lo, hi) == (0, 999), "实际 %r" % ((lo, hi),))
    check("模拟 updateAllInfo 的 cur..cur+999 区间", hi - lo == 999)


def test_checksum():
    print("\n[5] 校验字公式")
    # C# 整数除法向零截断
    check("C# 除法 -7/3 == -2", H.ChecksumState._csharp_div(-7, 3) == -2,
          "实际 %d" % H.ChecksumState._csharp_div(-7, 3))
    check("C# 除法 7/3 == 2", H.ChecksumState._csharp_div(7, 3) == 2)
    # cmd <= 1000 写 0
    s = H.ChecksumState()
    check("cmd=1000 写 0", s.next(1000, b"\x01\x02") == 0)
    check("cmd=1000 不改状态", s.value == 0)
    # 手算：初次、空正文、cmd=43706
    # 0 - 0 + 113 + 0 + (43706%23=6) + 0 + 7 = 126
    s = H.ChecksumState()
    check("43706 空正文 首包 == 126", s.next(43706, b"") == 126, "实际 %d" % s.value)
    # 正文 XOR 参与
    s2 = H.ChecksumState()
    v = s2.next(43706, b"\xAA\xAA")      # AA^AA == 0，xor 项不贡献
    check("正文 XOR==0 时只剩常量项", v == 126 + 2, "实际 %d" % v)
    s3 = H.ChecksumState()
    v3 = s3.next(43706, b"\xFF")
    check("单字节 FF 使 xor 项贡献 255", v3 == 113 + 1 + 6 + 255 + 7, "实际 %d" % v3)
    # 更严格：len%17 项
    s4 = H.ChecksumState()
    v4 = s4.next(43706, b"\x00" * 17)
    check("正文 17 字节 -> len%17==0 同 126", v4 == 126, "实际 %d" % v4)
    # 有状态递推
    s5 = H.ChecksumState()
    a = s5.next(43706, b"")
    b = s5.next(43706, b"")
    check("第二次 != 第一次（有状态）", a != b, "%d / %d" % (a, b))
    # 响应重置
    s6 = H.ChecksumState()
    s6.next(43706, b"")
    s6.observe_response(H.Header(length=17, version=0x31, cmd=1001, user_id=1, result=12345))
    check("1001 响应重置状态", s6.value == 12345, "实际 %d" % s6.value)


def test_peak_bodies():
    print("\n[6] 巅峰 BP 正文")
    body = peak.encode_peak_bp_ban(match_type=2, rival_user_id=1780028901, pets=[11, 22, 33])
    check("ban 正文 32 字节", len(body) == 32, "实际 %d" % len(body))
    from seerproto.codec import ByteReader
    vals = [ByteReader(body).read_i32() for _ in range(1)]
    r = ByteReader(body)
    ints = [r.read_i32() for _ in range(8)]
    check("ban 8 个 int", ints == [1, 2, 1780028901, 11, 22, 33, 0, 0], str(ints))

    first = peak.encode_peak_bp_first(2, 1780028901, 99)
    r = ByteReader(first)
    check("first 正文", [r.read_i32() for _ in range(8)] == [2, 2, 1780028901, 99, 0, 0, 0, 0])

    pick = peak.encode_peak_bp_pick(2, 1780028901, [1, 2, 3, 4, 5])
    r = ByteReader(pick)
    check("pick 正文", [r.read_i32() for _ in range(8)] == [3, 2, 1780028901, 1, 2, 3, 4, 5])
    try:
        peak.encode_peak_bp_pick(2, 1, [1, 2, 3])
        check("pick 只接受 5 只", False)
    except ValueError:
        check("pick 只接受 5 只", True)

    # 回包
    notify = b"".join(x.to_bytes(4, "big") for x in (2, 1780028901, 3210))
    d = peak.decode_peak_match_notify(notify)
    check("45141 解码", d["rivalUserID"] == 1780028901 and d["rivalScore"] == 3210)

    ban = b"".join(x.to_bytes(4, "big") for x in (0, 111, 222, 333))
    d = peak.decode_peak_ban(ban)
    check("45143 解码", d["my_banned"] == [111, 222, 333], str(d))

    check("match_type 映射 3v3", peak.match_type_of_peak_type(1) == 1)
    check("match_type 映射 6v6", peak.match_type_of_peak_type(2) == 2)
    check("match_type 映射 free", peak.match_type_of_peak_type(6) == 3)
    check("match_type 映射 otherFight", peak.match_type_of_peak_type(7) == 1)


def test_battle_bodies():
    print("\n[7] 战斗指令正文")
    check("2405 选技能正文 4 字节", len(peak.encode_use_skill(12345)) == 4)
    check("2405 正文==skillID", peak.encode_use_skill(12345) == (12345).to_bytes(4, "big"))
    check("2407 换人正文 4 字节", len(peak.encode_change_pet(1781289139)) == 4)
    check("2407 正文==catchTime",
          peak.encode_change_pet(1781289139) == (1781289139 & 0xFFFFFFFF).to_bytes(4, "big"))


def _build_pet_info(w, *, pet_id=5000, name="谱尼", catch=1780028901,
                    effects=0, is_generation=True, is_mark=True):
    """按 bags.decode_pet_info 的读取顺序反向写一条完整 PetInfo（342/334 + 24n）。"""
    w.write_u32(pet_id)                 # @0  id
    w.write_utf_fixed(name, 16)         # @4  name
    if is_generation:
        w.write_u32(1)                  # @20 generation
    for _ in range(14):                 # dv..speed（14 个 u32）
        w.write_u32(0)
    for _ in range(6):                  # ev_*（6 个 u32）
        w.write_u32(0)
    w.write_u32(4)                      # @104 丢弃项（写侧 skillNum）
    for _ in range(5):                  # 5 个技能槽（恒 5 条）
        w.write_u32(2001); w.write_u32(15)
    w.write_u32(catch)                  # @148 catchTime
    for _ in range(3):                  # catchMap/catchRect/catchLevel
        w.write_u32(0)
    for _ in range(3):                  # abilityMark/skillMark/commonMark
        w.write_u32(0)
    if is_mark:
        w.write_u32(0)                  # @176 commonMarkActived
    w.write_u16(effects)                # @180 effectCount（u16 BE）
    for _ in range(effects):            # 每条 24 字节
        w.write_u32(1); w.write_u8(0); w.write_u8(0); w.write_u16(0)
        for _ in range(16):
            w.write_u8(0)
    for _ in range(14):                 # resistance 56B
        w.write_u32(0)
    w.write_u32(0)                      # skinId
    w.write_u32(0)                      # assistMoveId
    for _ in range(3):                  # abilityValues
        w.write_u32(0)
    for _ in range(18):                 # 6 属性 × 3 场景 totals
        w.write_i32(0)
    for _ in range(3):                  # base/pvp/pve curHp
        w.write_u32(0)


def test_bag_decode_synthetic():
    print("\n[8] 背包响应解码（完整 PetInfo 342+24n）")
    from seerproto.codec import ByteWriter, ByteReader

    w = ByteWriter()
    w.write_u32(1)                          # 第一背包 1 只
    _build_pet_info(w, effects=0)
    w.write_u32(0)                          # 第二背包 0 只
    raw = w.to_bytes()
    out = bags.decode_backpack_response(raw)
    check("两组", len(out["groups"]) == 2, str(len(out["groups"])))
    check("第一组 1 只", out["groups"][0]["count"] == 1)
    pet = out["groups"][0]["pets"][0]
    check("宠物 id", pet["id"] == 5000)
    check("宠物名", pet["name"] == "谱尼")
    check("catchTime 解析正确（@148 锚点）", pet["catchTime"] == 1780028901)
    check("PetInfo 单条 342 字节", pet["_bytes"] == 342, "实际 %d" % pet["_bytes"])
    check("PetInfo 长度自检", pet["_len_ok"])
    check("背包响应 complete", out["complete"], out["tail"].hex())

    # 带 2 个 effect：342 + 48 = 390
    w2 = ByteWriter()
    w2.write_u32(1)
    _build_pet_info(w2, effects=2)
    out2 = bags.decode_backpack_response(w2.to_bytes())
    pet2 = out2["groups"][0]["pets"][0]
    check("带 2 个 effect 单条 390 字节", pet2["_bytes"] == 390, "实际 %d" % pet2["_bytes"])
    check("effectCount", pet2["effectCount"] == 2)
    check("带 effect 仍完整", out2["complete"], out2["tail"].hex())

    # 战斗初始化模式
    w3 = ByteWriter()
    _build_pet_info(w3, is_generation=False, is_mark=False)
    pet3 = bags.decode_pet_info(ByteReader(w3.to_bytes()), is_generation=False, is_mark=False)
    check("isG/isMark=false 单条 334 字节", pet3["_bytes"] == 334, "实际 %d" % pet3["_bytes"])
    check("isG/isMark=false 无 generation", "generation" not in pet3)
    check("isG/isMark=false 无 commonMarkActived", "commonMarkActived" not in pet3)

    # 仓库新协议（effectCount 是 int32）
    w4 = ByteWriter()
    w4.write_u32(1)
    for v in (6000, 1780028901, 1, 100, 0, 0, 0):
        w4.write_u32(v)
    out4 = bags.decode_storage_response(w4.to_bytes(), is_new=True)
    check("仓库 catchTime", out4["items"][0]["catchTime"] == 1780028901)
    check("仓库 level", out4["items"][0]["level"] == 100)
    check("仓库记录 28 字节", out4["parsed_bytes"] == 4 + 28, "实际 %d" % out4["parsed_bytes"])


def test_other_pet_info():
    print("\n[13] OtherPeoplePetInfo 170 字节定长（41635 对手阵容）")
    from seerproto.codec import ByteWriter

    check("单条长度常量 170", bags.OTHER_PET_INFO_LEN == 170)

    w = ByteWriter()
    w.write_u32(2)                       # count
    w.write_u32(0)                       # 读后丢弃
    for catch, useflag in ((1780028901, 1), (1781289139, 7)):
        w.write_u32(catch)               # catchTime
        w.write_u32(useflag)             # useflag
        w.write_u32(5000)                # id
        w.write_u32(100)                 # level
        for _ in range(15):              # 剩余 15 个 BE32（共 19 个）
            w.write_u32(0)
        for _ in range(6):               # evlist 6×u8
            w.write_u8(0)
        w.write_u32(4)                   # skillCount
        for _ in range(5):               # 恒 5 条技能
            w.write_u32(2001); w.write_u32(15)
        for _ in range(6):               # activated_sp_moves
            w.write_u32(0)
        for _ in range(3):               # mintmarks
            w.write_u32(0)
        w.write_u32(0)                   # common_slot_activated
        w.write_u32(7)                   # skinId
    raw = w.to_bytes()
    check("41635 期望总长 8+170×2", len(raw) == 8 + 170 * 2, "实际 %d" % len(raw))

    out = bags.decode_other_pet_response(raw)
    check("41635 count", out["count"] == 2)
    check("41635 complete", out["complete"], out.get("error", ""))
    check("第一条 catchTime", out["pets"][0]["catchTime"] == 1780028901)
    check("useflag=1 -> bag1", out["pets"][0]["bag"] == "bag1")
    check("useflag=7 -> bag2", out["pets"][1]["bag"] == "bag2")
    check("第一条 skinId", out["pets"][0]["skinId"] == 7)
    check("evlist 6 项", len(out["pets"][0]["evlist"]) == 6)
    check("技能槽恒 5 条", len(out["pets"][0]["skillSlots"]) == 5)

    bad = bags.decode_other_pet_response(raw[:-10])
    check("41635 短正文被识别为缺口", "error" in bad, str(bad.get("error", "")))


def test_two_checksum_profiles():
    print("\n[9] 两套校验公式（游戏服 SocketEncryptImpl / 登录网关 SocketImpl）")
    # 游戏服：-x/3 +113 + len%17 + cmd%23 + xor + 7
    g = H.ChecksumState()
    v_game = g.next(46046, b"")
    # 0 - 0 + 113 + 0 + (46046%23) + 0 + 7 ; 46046 = 23*2002 = 46046 -> 余 0
    check("游戏服 46046 空正文 == 120", v_game == 120, "实际 %d" % v_game)
    # 网关：-x/7 +147 + (len+17)%21 + cmd%13 + xor  （没有末尾 +7）
    w = H.GatewayChecksumState()
    v_gw = w.next(1001, b"")   # 但 1001>1000 会算
    exp = 0 - 0 + 147 + (0 + 17) % 21 + (1001 % 13) + 0
    check("网关 1001 空正文", v_gw == exp, "期望 %d 实际 %d" % (exp, v_gw))
    check("网关 cmd<=1000 写 0", H.GatewayChecksumState().next(103, b"\x01\x02") == 0)
    # 两套公式必须不同（防止有人混用）
    check("两套公式结果不同",
          H.ChecksumState().next(45144, b"\x01\x02\x03")
          != H.GatewayChecksumState().next(45144, b"\x01\x02\x03"))
    # 登录成功判定：result <= 1000
    check("result=0 成功", H.is_success(0))
    check("result=1000 成功", H.is_success(1000))
    check("result=1001 失败", not H.is_success(1001))
    check("result=10001 失败", not H.is_success(10001))
    # 心跳常量
    check("心跳命令 1002", H.HEARTBEAT_CMD == 1002)
    check("心跳间隔 10s", H.HEARTBEAT_INTERVAL_S == 10)


def test_kvalue():
    print("\n[10] KTool 多值查询（46046 / 41206）")
    from seerproto import kvalue

    check("46046 常量", kvalue.CMD_GET_MULTI_FOREVER == 46046)
    check("41206 常量", kvalue.CMD_GAME_GET_PLAYER_INFO == 41206)
    q = kvalue.encode_multi_value_query([3306, 3307, 3308])
    check("请求正文 = 4+4n", len(q) == 4 + 12, "实际 %d" % len(q))
    check("请求 数量前缀", int.from_bytes(q[:4], "big") == 3)
    check("请求 首个 ID", int.from_bytes(q[4:8], "big") == 3306)
    try:
        kvalue.encode_multi_value_query([])
        check("空数组拒绝", False)
    except ValueError:
        check("空数组拒绝", True)

    body = (2).to_bytes(4, "big") + (3307).to_bytes(4, "big") + (1234).to_bytes(4, "big")
    d = kvalue.decode_multi_value_response(body)
    check("响应 count", d["count"] == 2)
    check("响应 values", d["values"] == [3307, 1234], str(d["values"]))
    check("响应无剩余", d["tail"] == b"")

    mids, pids = kvalue.peak_state_query_ids()
    check("BP 状态 ID 数量", (len(mids), len(pids)) == (8, 14), "%d/%d" % (len(mids), len(pids)))
    st = kvalue.peak_state_from_values([0] * len(mids), [0] * len(pids))
    check("BP 状态映射 curStep", "curStep" in st["multi"].values() or 3307 in st["multi"])
    check("BP 状态映射 14=首发", st["player"][14] == 0)

    # 端到端：套一个真实封包
    body_q = kvalue.encode_multi_value_query(sorted(kvalue.PEAK_MULTI_VALUE_IDS))
    st_ck = H.ChecksumState()
    pkt = H.build_packet(46046, 0x376CB0E7, body_q, st_ck)
    f = list(framing.iter_frames(pkt))[0]
    check("46046 整包命令码", f.header.cmd == 46046)
    check("46046 整包长度", f.header.length == 17 + len(body_q))
    check("46046 正文往返", f.body == body_q)


def _build_attack_value(w, *, uid=111, skill=2001, rnd=5, catch=1780028901,
                        lost=120, remain=800, maxself=1000, specials=(0,) * 11 + (0,)):
    """按 battle.decode_attack_value 的**读取顺序**反向写一段，用于往返测试。"""
    for v in (uid, skill, rnd, catch, 3, 1, lost, lost, 0, remain, 1000, 0, 0):
        w.write_i32(v)                       # userID..petStatus（13 个）
    w.write_i32(2)                           # skillCount
    w.write_i32(2001); w.write_i32(15)
    w.write_i32(2002); w.write_i32(10)
    w.write_i32(1)                           # isCrit
    w.write_u8(1); w.write_u8(7)             # statusCount + status[0]
    w.write_i32(len(specials))
    for v in specials:
        w.write_i32(v)
    w.write_i32(1)                           # sideEffectCount
    w.write_i32(1); w.write_i32(2); w.write_i32(3)
    w.write_i32(0)                           # battleLv
    w.write_i32(0)                           # changeBitset
    w.write_i32(1)                           # priority
    w.write_u32(1)                           # immunizationCount
    w.write_i32(0x19)                        # (v&0xF)==9 -> True
    w.write_i32(1)                           # changeHpCount
    for v in (catch, remain, maxself, 0, 0, 0):
        w.write_u32(v)                       # 6×BE32
    w.write_u8(1)                            # imprintNum
    w.write_i16(11); w.write_u8(2)           # 印记条目 3 字节
    w.write_i32(0)                           # requireSwitchCatchTime
    w.write_i32(maxself)                     # maxHpSelf
    w.write_i32(900)                         # maxHpOther
    w.write_i32(0)                           # secretLaw
    w.write_i32(1); w.write_i32(3)           # runawayCount + mark
    w.write_u16(4); w.write_u8(2)            # myFieldId / rounds
    w.write_u16(0); w.write_u8(0)            # neturalField
    w.write_u8(1); w.write_i16(9); w.write_u8(1)   # imprintList 1 条
    w.write_i32(1)                           # signCount
    w.write_i32((2 << 16) | 9)               # 打包 id=9 lv=2
    w.write_i32(77)                          # spValue
    for _ in range(5):
        w.write_i32(0)                       # lockedSkillArr
    w.write_i32(1); w.write_i32(2)           # skillResultCount + 值
    w.write_i32(0); w.write_i32(0)           # zhuijiId / zhuijiHurt
    for _ in range(4):
        w.write_u32(10000)                   # btl_elemtype/transform/restraint ×2
    for _ in range(5):
        w.write_u32(0)                       # display_move_ids


def test_battle_module():
    print("\n[11] 战斗结构体（2505/2506/2407/2406）")
    from seerproto import battle
    from seerproto.codec import ByteWriter

    # --- 2506 FIGHT_OVER ---
    check("2506 正文长度常量 57", battle.FIGHT_OVER_BODY_LEN == 57)
    w = ByteWriter()
    w.write_u8(6)                 # type
    for v in (2, 1780028901, 1, 0, 0, 0, 0, 0, 0, 5, 10, 1000, 2000, 17):
        w.write_i32(v)            # reason..roundNum（13 个）
    body = w.to_bytes()
    check("2506 构造出 57 字节", len(body) == 57, "实际 %d" % len(body))
    fo = battle.decode_fight_over(body)
    check("2506 length_ok", fo["length_ok"])
    check("2506 reason", fo["reason"] == 2)
    check("2506 reasonName", fo["reasonName"] == "操作超时")
    check("2506 winnerID", fo["winnerID"] == 1780028901)
    check("2506 roundNum", fo["roundNum"] == 17)
    check("2506 胜判定", battle.fight_over_winner(fo, 1780028901) is True)
    check("2506 负判定", battle.fight_over_winner(fo, 999) is False)
    fo7 = dict(fo); fo7["reason"] = 7
    check("2506 切磋不判胜负", battle.fight_over_winner(fo7, 1780028901) is None)
    bad = body[:-1]
    check("2506 长度不符被标记", battle.decode_fight_over(bad)["length_ok"] is False)

    # --- 2505 UseSkillInfo 往返 ---
    w = ByteWriter()
    _build_attack_value(w, uid=111, remain=800, specials=(0,) * 11 + (0,))
    _build_attack_value(w, uid=222, remain=650, specials=(0,) * 11 + (0,))
    body = w.to_bytes()
    info = battle.decode_use_skill_info(body)
    check("2505 段数 == 2", len(info["segments"]) == 2, "实际 %d" % len(info["segments"]))
    check("2505 complete（无残余）", info["complete"],
          "解析 %d / 共 %d" % (info["parsed_bytes"], len(body)))
    check("2505 round 取自 first", info["round"] == 5)
    first = info["segments"][0]
    check("2505 first userID", first["userID"] == 111)
    check("2505 first remainHp", first["remainHp"] == 800)
    check("2505 first 攻击次数", first["atkTimes"] == 1)
    check("2505 first 效果=克制", first["effectName"] == "克制")
    check("2505 first skillList", first["skillList"][0]["skillId"] == 2001)
    check("2505 first 印记 1 条", len(first["imprintList"]) == 1)
    check("2505 first 战印 id/lv", (first["signInfo"][0]["id"], first["signInfo"][0]["lvNum"]) == (9, 2))
    check("2505 first 免疫判定", first["immunizationStates"] == [True])
    check("2505 first 队伍血线", first["changehps"][0]["hp"] == 800)
    check("2505 second userID", info["segments"][1]["userID"] == 222)

    # 追加攻击：specailArr[10] == 1
    specials = [0] * 11
    specials[10] = 1
    w2 = ByteWriter()
    _build_attack_value(w2, uid=111, specials=tuple(specials))
    _build_attack_value(w2, uid=222, specials=(0,) * 11 + (0,))
    _build_attack_value(w2, uid=111, specials=(0,) * 11 + (0,))   # extra
    info2 = battle.decode_use_skill_info(w2.to_bytes())
    check("2505 追加攻击 -> 3 段", len(info2["segments"]) == 3, "实际 %d" % len(info2["segments"]))
    check("2505 追加段标签",
          info2["segments"][1]["_role"] == "first_extraAttack",
          info2["segments"][1]["_role"])
    check("2505 追加段 complete", info2["complete"],
          "解析 %d / 共 %d" % (info2["parsed_bytes"], len(w2.to_bytes())))

    # --- 2406 UsePetItemInfo ---
    w3 = ByteWriter()
    for v in (1, 30001, 850, 200, 9):
        w3.write_i32(v)
    it = battle.decode_use_pet_item_info(w3.to_bytes())
    check("2406 length_ok", it["length_ok"])
    check("2406 userHP", it["userHP"] == 850)
    check("2406 round", it["round"] == 9)

    # --- 2406 C2S 请求（12 字节正文，与 S2C 通知不同）---
    req = battle.encode_item_request(1781289139, 300157)
    check("2406 请求正文 12 字节", len(req) == 12, str(len(req)))
    rq = battle.decode_item_request(req)
    check("2406 请求 length_ok", rq["length_ok"])
    check("2406 请求 实例ID", rq["instanceID"] == 1781289139)
    check("2406 请求 道具ID", rq["itemID"] == 300157)
    check("2406 请求 固定0", rq["reserved"] == 0)

    # --- 2407 ChangePetInfo 往返 ---
    w4 = ByteWriter()
    w4.write_i32(111)                 # userID
    w4.write_i32(5000)                # petID
    w4.write_i32(1780028901)          # catchTime
    w4.write_utf_fixed("谱尼", 16)
    for v in (100, 800, 1000):        # level hp maxHp
        w4.write_i32(v)
    w4.write_i32(1); w4.write_i32(2001); w4.write_i32(15)   # skillList
    for _ in range(14):
        w4.write_u32(0)               # resistance 56B
    w4.write_i32(0)                   # skinId
    w4.write_i32(0)                   # changehps count
    for v in (0, 0, 0):               # xinHp xinMaxHp isChangeFace
        w4.write_i32(v)
    w4.write_i32(0)                   # runaway count
    for _ in range(6):                # holyAndEvil..mulingBuff
        w4.write_i32(0)
    w4.write_u16(1); w4.write_u8(2)   # myFieldId/rounds
    w4.write_u16(0); w4.write_u8(0)   # neturalField
    w4.write_u8(0)                    # imprintNum
    w4.write_u32(0)                   # signCount
    for _ in range(5):
        w4.write_i32(0)               # lockedSkillArr
    w4.write_u32(0); w4.write_u32(0)  # commonChangeFaceValue / btl_elemtype
    for _ in range(5):
        w4.write_u32(0)               # display_move_ids
    cp = battle.decode_change_pet_info(w4.to_bytes())
    check("2407 complete", cp["complete"],
          "解析 %d / 共 %d" % (cp["parsed_bytes"], len(w4.to_bytes())))
    check("2407 catchTime", cp["catchTime"] == 1780028901)
    check("2407 petName", cp["petName"] == "谱尼")
    check("2407 hp", cp["hp"] == 800)
    check("2407 2 字节字段 myFieldId", cp["myFieldId"] == 1)
    check("2407 1 字节字段 myFieldRounds", cp["myFieldRounds"] == 2)


def test_pet_effect_info():
    print("\n[12] PetEffectInfo 定长 24 字节（消除 20/24 歧义）")
    from seerproto.codec import ByteWriter

    w = ByteWriter()
    w.write_u32(30001)      # itemId
    w.write_u8(3)           # status = 3（启用 args_all[num]=num2 分支）
    w.write_u8(1)           # leftCount
    w.write_u16(171)        # effectID = 171（战队科技特化分支）
    # 8 组 (值, 高位标志)
    for lo, hi in ((1, 0), (5, 0), (2, 0), (7, 0), (3, 0), (9, 0), (0x21, 0), (0x12, 0)):
        w.write_u8(lo)
        w.write_u8(hi)
    raw = w.to_bytes()
    check("PetEffectInfo 构造出 24 字节", len(raw) == 24, "实际 %d" % len(raw))

    from seerproto.codec import ByteReader
    r = ByteReader(raw)
    d = bags.decode_pet_effect_info(r)
    check("消费 24 字节", r.pos == 24, "实际 %d" % r.pos)
    check("itemId", d["itemId"] == 30001)
    check("status", d["status"] == 3)
    check("effectID（2 字节）", d["effectID"] == 171)
    check("8 组参数", len(d["args_8x_le16"]) == 8)
    # status==3 时额外写入 args_all[num]=num2，所以共 4 组键值
    check("args_all 四组键值（status=3 多一组）", d["args_all"] == {1: 5, 2: 7, 3: 9, 33: 18},
          str(d["args_all"]))
    check("战队科技加成", d["team_tech_add"] == [1, 5, 2, 7, 3, 9])
    # 0x21 = 33 -> 33%16=1, 2 ; 0x12=18 -> 2,1,0
    check("战队科技等级", d["team_tech_level"] == [1, 2, 0, 2, 1, 0],
          str(d["team_tech_level"]))

    # 高位标志分支：值 + 标志*256
    w2 = ByteWriter()
    w2.write_u32(1); w2.write_u8(0); w2.write_u8(0); w2.write_u16(0)
    w2.write_u8(0x20); w2.write_u8(1)      # -> 0x20 + 256 = 288
    for _ in range(14):
        w2.write_u8(0)
    r2 = ByteReader(w2.to_bytes())
    d2 = bags.decode_pet_effect_info(r2)
    check("高位标志参与计算", d2["args_8x_le16"][0]["value"] == 288,
          str(d2["args_8x_le16"][0]))
    check("非 171 不产 team_tech", "team_tech_add" not in d2)

    # 仓库响应 = BE32 count + count×记录；每条记录 = 7×4 + 24×effectCount
    w3 = ByteWriter()
    w3.write_u32(1)                                # count = 1 条
    for v in (6000, 1780028901, 1, 100, 0, 0, 1):   # 7 个 BE32（最后是 effectCount=1）
        w3.write_u32(v)
    w3.write_u32(1); w3.write_u8(0); w3.write_u8(0); w3.write_u16(0)
    for _ in range(16):
        w3.write_u8(0)
    out = bags.decode_storage_response(w3.to_bytes(), is_new=True)
    check("仓库 1 条记录含 1 个 effect 可完整解析", out["tail"] == b"",
          out["tail"].hex())
    check("仓库记录长度 = 28+24", out["parsed_bytes"] == 4 + 28 + 24,
          "实际 %d" % out["parsed_bytes"])


def test_expert_bp():
    print("\n[14] 专家（精英）模式 BP：41478/41479/41480 通道")
    from seerproto.codec import ByteWriter, ByteReader

    check("41478 init_info 常量", peak.CMD_PVPFIGHT_GAME_INIT_INFO == 41478)
    check("41479 game_play 常量", peak.CMD_PVPFIGHT_GAME_PLAY == 41479)
    check("41480 turn_over 常量", peak.CMD_PVPFIGHT_GAME_TURN_OVER_NOTIFY == 41480)
    check("专家模式 battle_mode == 107", peak.EXPERT_BP_BATTLE_MODE == 107)
    check("op_type 1..4 都有语义", all(i in peak.EXPERT_BP_OP_TYPES for i in (1, 2, 3, 4)))

    # ---- 41479 请求 ----
    body = peak.encode_pvpfight_game_play(1, 111, 222)
    check("41479 正文 12 字节", len(body) == 12, "实际 %d" % len(body))
    r = ByteReader(body)
    check("41479 三字段", [r.read_i32() for _ in range(3)] == [1, 111, 222])
    check("41479 单只时 op_petid2=0",
          peak.encode_pvpfight_game_play(4, 5) == (4).to_bytes(4, "big")
          + (5).to_bytes(4, "big") + b"\x00" * 4)

    # ---- 41479 回包 ----
    d = peak.decode_pvpfight_game_play_result((0).to_bytes(4, "big"))
    check("41479 result=0 -> ok", d["ok"] is True)
    d = peak.decode_pvpfight_game_play_result((1).to_bytes(4, "big"))
    check("41479 result>0 -> 失败", d["ok"] is False)

    # ---- 41478 / 41480 正文 ----
    def build_choose_pet(w, uid, hand, lastop, bans, opstatus):
        for v in (uid, hand, lastop):
            w.write_u32(v)
        for v in bans:
            w.write_u32(v)
        for pid, st in opstatus:
            w.write_u32(pid); w.write_u32(st)
        assert w  # noqa

    w = ByteWriter()
    w.write_u32(107)                       # battle_mode
    # 两个 choose_pet_t（各 80 字节）
    build_choose_pet(w, 111, 1, 0, [1, 2, 3], [(5000 + i, i) for i in range(7)])
    build_choose_pet(w, 222, 2, 2, [4, 5, 6], [(6000 + i, i) for i in range(7)])
    for v in (111, 3, 25, 3, 1):           # turn_user_id / round / remain / optype_type / optype_num
        w.write_u32(v)
    w.write_u32(1)                         # banpick count
    w.write_u32(5000); w.write_u32(111); w.write_u32(1)   # banpick_pet_t
    raw = w.to_bytes()
    check("41478 期望长度 4+160+20+16", len(raw) == 4 + 160 + 20 + 16, "实际 %d" % len(raw))

    info = peak.decode_pvpfight_game_init_info(raw)
    check("41478 complete", info["complete"], info["tail"].hex())
    check("41478 battle_mode", info["battle_mode"] == 107)
    check("41478 识别为专家模式", info["is_expert_mode"] is True)
    check("41478 optype_type", info["optype_type"] == 3)
    check("41478 optype_name", info["optype_name"].startswith("BAN"))
    check("41478 optype_num", info["optype_num"] == 1)
    check("41478 两个 choose_pet", len(info["choose_pet_infos"]) == 2)
    check("41478 我方 hand_seq", info["choose_pet_infos"][0]["pvpuser_hand_seq"] == 1)
    check("41478 我方 last_opinfo=0", info["choose_pet_infos"][0]["pvpuser_last_opinfo"] == 0)
    check("41478 对方 last_opinfo=2（已被代操作）",
          info["choose_pet_infos"][1]["pvpuser_last_opinfo"] == 2)
    check("41478 ban_petids 3 个", info["choose_pet_infos"][0]["pvpuser_ban_petids"] == [1, 2, 3])
    check("41478 opstatus 7 个", len(info["choose_pet_infos"][0]["pet_opstatus_infos"]) == 7)
    check("41478 banpick 1 条", len(info["banpick_pet_infos"]) == 1)
    check("41478 banpick state=禁用", info["banpick_pet_infos"][0]["pet_state"] == peak.PET_STATE_DISABLED)

    # 41480 与 41478 同构：直接复用解码器
    info2 = peak.decode_pvpfight_game_init_info(raw)
    check("41480 复用同一解码器", info2["complete"] and info2["optype_type"] == 3)

    # 分发器认得这三条
    check("分发器 41478", peak.decode(41478, raw)["complete"])
    check("分发器 41480", peak.decode(41480, raw)["complete"])
    check("分发器 41479", peak.decode(41479, (0).to_bytes(4, "big"))["ok"] is True)


def main():
    for fn in (test_framing, test_cmd_names, test_header_roundtrip, test_warehouse_body,
               test_checksum, test_peak_bodies, test_battle_bodies, test_bag_decode_synthetic,
               test_two_checksum_profiles, test_kvalue, test_battle_module,
               test_pet_effect_info, test_other_pet_info, test_expert_bp):
        fn()
    print("\n" + "=" * 60)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  -", f)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
