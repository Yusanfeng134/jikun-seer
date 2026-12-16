# -*- coding: utf-8 -*-
"""UserInfo.setForLoginInfo 字节位置模拟器（v2，严格按反编译源码行序）。

源码: C:\\pktcap\\swf_src_core\\scripts\\com\\robot\\core\\info\\UserInfo.as:750-1048
子解析器:
  PetManager.initData -> PetInfo(data,true,true,false)
  PetInfo -> 5*PetSkillInfo(8B) + effectCount*PetEffectInfo(24B) + PetResistanceInfo(56B)
  TeamInfo(param) = 6*u32 ; TeamPKInfo = 2*u32 ; PeopleItemInfo(u32,0) = 4B
"""
from __future__ import annotations


class Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.pos = pos
        self.log = []

    def need(self, n):
        if self.pos + n > len(self.d):
            raise EOFError("need %d bytes at %d (len %d)" % (n, self.pos, len(self.d)))

    def u8(self):
        self.need(1)
        v = self.d[self.pos]
        self.pos += 1
        return v

    def i8(self):
        v = self.u8()
        return v - 256 if v >= 128 else v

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

    def i32(self):
        v = self.u32()
        return v - 0x100000000 if v >= 0x80000000 else v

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

    def mark(self, name):
        self.log.append((name, self.pos))


def pet_info(r: Reader) -> None:
    start = r.pos
    r.u32()                        # id
    r.utf(16)                      # name
    r.u32()                        # generation
    for _ in range(14):            # dv..speed
        r.u32()
    for _ in range(6):             # ev_hp..ev_sp
        r.u32()
    r.u32()                        # 1 extra readUnsignedInt
    r.mark("pet%d_skills" % (start)) if False else None
    for _ in range(5):             # SKILL_NUM = 5, PetSkillInfo 8B
        r.u32()
        r.u32()
    for _ in range(7):             # catchTime..commonMark
        r.u32()
    r.u32()                        # commonMarkActived
    effect_count = r.u16()
    for _ in range(effect_count):  # PetEffectInfo = 8B header + 8*2B
        r.u32()
        r.u8()
        r.u8()
        r.u16()
        for _ in range(8):
            r.u8()                 # ai low
            r.u8()                 # checkAdd high byte
    for _ in range(14):            # PetResistanceInfo 56B
        r.u32()
    r.u32()                        # skinId
    r.u32()                        # assistMoveId
    for _ in range(3):             # abilityValues 3*u32
        r.u32()
    for _ in range(18):            # base/pvp/pve × 6
        r.u32()
    for _ in range(3):             # base_curHp/pvp_curHp/pve_curHp
        r.u32()
    assert r.pos - start == 342 + effect_count * 24, (r.pos - start, effect_count)


def simulate(body: bytes, verbose: bool = False) -> Reader:
    r = Reader(body)
    r.u32()                        # userID
    r.u32()                        # regTime
    r.utf(16)                      # nick
    for _ in range(5):             # decorateList PeopleItemInfo ×5
        r.u32()
    r.u32(); r.u32()               # 2 unused
    r.u32()                        # _loc4_
    r.u32()                        # unused
    r.u32()                        # coins
    r.u32()                        # _loc5_ vip bitfield
    r.u8()                         # _loc6_
    r.u8()                         # cuteType
    r.u32()                        # dsFlag
    r.u32()                        # color
    r.u32()                        # texture
    r.u32()                        # energy
    r.u8()                         # fireBuff
    r.u32()                        # jobTitle
    r.u32()                        # isActive
    for _ in range(4):             # oldSeerInvateCount..totalGiftCount
        r.u32()
    r.u32()                        # getGiftDate
    r.u32()                        # getGiftTime
    for _ in range(4):             # fightBadge..fightRoyale
        r.u32()
    r.u32()                        # mapID
    r.u32(); r.u32()               # pos
    r.u32()                        # timeToday
    r.u32()                        # lastLoginTime
    r.u32()                        # timeLimit
    r.u32()                        # logintimeThisTime
    for _ in range(4):             # halfday flags (readByte)
        r.i8()
    r.u32()                        # loginCnt
    r.u32()                        # inviter
    r.u32()                        # newInviteeCnt
    r.u32()                        # isFamous
    r.u32()                        # vipTitle
    r.u32()                        # vipLevel
    r.u32()                        # vipValue
    r.u32()                        # vipStage
    r.u32()                        # autoCharge
    r.u32()                        # vipEndTime
    r.u32()                        # freshManBonus
    r.take(80)                     # nonoChipList
    r.take(300)                    # dailyResArr
    r.take(7)                      # summerHolidaysArr
    r.take(23)                     # dailyTaskWeekHotArr
    r.take(200)                    # bufferRecordArr
    r.mark("after_bitfields")
    for _ in range(14):            # teacherID .. maxStage
        r.u32()
    r.u32(); r.u32()               # 2 unused
    for _ in range(14):            # curKingStage .. threeTimes
        r.u32()
    r.u8()                         # dragonStatus
    for _ in range(13):            # autoFight .. vipScore
        r.u32()
    n = r.u32()                    # _loc12_
    for _ in range(n):
        r.u32()
    for _ in range(9):             # mountId..superNono
        r.u32()
    r.u32()                        # _loc16_ nono bitfield
    r.u32()                        # nonoColor
    r.utf(16)                      # nonoNick
    r.u32()                        # nonoChangeToPet
    for _ in range(6):             # TeamInfo
        r.u32()
    for _ in range(2):             # TeamPKInfo
        r.u32()
    for _ in range(3):             # redball/blueball/yellowball
        r.u32()
    r.take(20)                     # reserved
    r.take(1000)                   # TasksManager bits (1000 bytes)
    r.mark("after_tasks")
    pet_num = r.u32()
    r.mark("pet_num=%d" % pet_num)
    for _ in range(pet_num):
        pet_info(r)
    r.mark("after_pets1")
    second_num = r.u32()
    r.mark("second_pet_num=%d" % second_num)
    for _ in range(second_num):
        pet_info(r)
    r.mark("after_pets2")
    clothes_num = r.u32()
    r.mark("clothes_num=%d" % clothes_num)
    for _ in range(clothes_num):
        r.u32(); r.u32()
    r.mark("after_clothes")
    for _ in range(11):            # topStatus..topStatus11
        r.u32()
    for _ in range(9):             # aresUnionTeam..lordOfWarTeamId
        r.u32()
    r.mark("end")
    return r


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        body = open(p, "rb").read()
        r = None
        try:
            r = simulate(body)
            print("%s: len=%d end_pos=%d remain=%d  remain==4? %s" % (
                p, len(body), r.pos, len(body) - r.pos, len(body) - r.pos == 4))
            for name, pos in r.log:
                print("   %-28s pos=%d" % (name, pos))
        except Exception as e:  # noqa
            print("%s: FAIL %r pos=%d" % (p, e, r.pos if r else -1))
