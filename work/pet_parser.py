# -*- coding: utf-8 -*-
"""从 TMF 1001 init body 解析宠物列表（catchTime / 技能 / 等级），用于 BP 与战斗决策。

严格按 UserInfo.setForLoginInfo → PetManager.initData → PetInfo 的读取顺序。
"""
from __future__ import annotations

SKILL_NUM = 5


class R:
    def __init__(self, d: bytes, pos: int = 0):
        self.d = d
        self.pos = pos

    def need(self, n):
        if self.pos + n > len(self.d):
            raise EOFError("need %d at %d len %d" % (n, self.pos, len(self.d)))

    def u8(self):
        self.need(1)
        v = self.d[self.pos]
        self.pos += 1
        return v

    def u16(self):
        self.need(2)
        v = int.from_bytes(self.d[self.pos:self.pos + 2], "big")
        self.pos += 2
        return v

    def u32(self):
        self.need(4)
        v = int.from_bytes(self.d[self.pos:self.pos + 4], "big")
        self.pos += 4
        return v

    def utf(self, n):
        self.need(n)
        raw = self.d[self.pos:self.pos + n]
        self.pos += n
        return raw.split(b"\x00")[0].decode("utf-8", "replace")

    def take(self, n):
        self.need(n)
        raw = self.d[self.pos:self.pos + n]
        self.pos += n
        return raw


def parse_pet(r: R, second=False):
    start = r.pos
    p = {"idx": start}
    p["id"] = r.u32()
    p["name"] = r.utf(16)
    p["generation"] = r.u32()
    p["attrs"] = [r.u32() for _ in range(14)]
    p["ev"] = [r.u32() for _ in range(6)]
    p["extra"] = r.u32()
    p["skills"] = [(r.u32(), r.u32()) for _ in range(SKILL_NUM)]
    seven = [r.u32() for _ in range(7)]
    p["catchTime"] = seven[0]
    p["seven"] = seven
    p["commonMarkActived"] = r.u32()
    effect_count = r.u16()
    p["effect_count"] = effect_count
    for _ in range(effect_count):
        r.u32(); r.u8(); r.u8(); r.u16()
        for _ in range(8):
            r.u8(); r.u8()
    r.take(14 * 4)          # PetResistanceInfo 56B
    p["skinId"] = r.u32()
    p["assistMoveId"] = r.u32()
    r.take(3 * 4)           # abilityValues
    r.take(18 * 4)          # base/pvp/pve x6
    r.take(3 * 4)           # curHp
    assert r.pos - start == 342 + effect_count * 24, (r.pos - start, effect_count)
    return p


def parse_pets(body: bytes, verbose=False):
    """返回 (info_dict, r)。info 包含 nick/userID 与 pets 列表。"""
    r = R(body)
    uid = r.u32()
    reg_time = r.u32()
    nick = r.utf(16)
    r.take(5 * 4)                    # decorateList
    r.u32(); r.u32()
    l4 = r.u32()
    r.u32()
    coins = r.u32()
    vip = r.u32()
    r.u8()
    cute = r.u8()
    r.take(10 * 4)                   # dsFlag,color,texture,energy,fireBuff,jobTitle,isActive,oldSeerInvateCount,blanketInvateCount,toDayGetGiftCount
    r.take(2 * 4)                    # totalGiftCount,getGiftDate... (继续按位置模拟器逐字段)
    # 抛给上层：不精确逐字段会错位；这里直接复用 position_sim 的完整顺序
    raise RuntimeError("use parse_pets_full")


def parse_pets_full(body: bytes):
    """完整复刻 position_sim.simulate()，并在 pet 段收集宠物信息。"""
    pets = []
    r = R(body)
    r.u32()          # userID
    r.u32()          # regTime
    r.utf(16)        # nick
    for _ in range(5):
        r.u32()      # decorateList
    r.u32(); r.u32()
    r.u32(); r.u32(); r.u32(); r.u32()   # _loc4, unused, coins, vip
    r.u8(); r.u8()                       # _loc6, cuteType
    r.u32() * 0
    # dsFlag,color,texture,energy
    for _ in range(4):
        r.u32()
    r.u8()           # fireBuff
    for _ in range(2):
        r.u32()      # jobTitle, isActive
    for _ in range(5):
        r.u32()      # oldSeerInvateCount..getGiftTime(5: old,blanket,today,total,getGiftDate,getGiftTime = 6)
    # 上面不确定，直接在 simulate 顺序上继续 —— 用 position_sim 作为权威
    import sys
    sys.path.insert(0, r"E:\seer研究室\work\init_verify")
    import position_sim
    # 用 position_sim.simulate 跑一遍得到日志/终点，再单独在 pets 段解析
    sim = position_sim.simulate(body)
    # 从日志里拿 pet 段位置
    mark = {}
    for name, pos in sim.log:
        mark[name] = pos
    # 重新定位：pet_num 在 after_gift 之后 —— position_sim 没有在 pet_num 前打点，
    # 所以用「after_pets1 之前」的技巧：重跑并记录
    # 改为：直接重写 simulate 的 pet 段前的位置（用 position_sim 的 Reader 调用）
    return None


if __name__ == "__main__":
    import sys
    sys.path.insert(0, r"E:\seer研究室\work\init_verify")
    import position_sim
    for p in sys.argv[1:]:
        body = open(p, "rb").read()
        r = position_sim.simulate(body)
        print(p, "len", len(body), "end", r.pos)
        # 在 simulate 的 log 里没有 pet 起点，先打印 log
        for name, pos in r.log:
            print("   ", name, pos)
