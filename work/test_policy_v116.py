# -*- coding: utf-8 -*-
"""v1.0.16 策略离线自测：禁选/选人/核心保护 基本正确性。"""
import sys

sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"C:\pktcap\client")

import battle_policy as BP  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

pol = BP.get_policy()
body = open(r"E:\seer研究室\work\init_919067599.bin", "rb").read()
_end, my_pets = parse_pet_segments(body)
print("我方宠物:", ["%08X" % p["catchTime"] for p in my_pets])

opp_species = [0x1388, 0x0DBC, 0x0E35, 0x127C, 0x1223, 0x1245]
opp = [{"catchTime": 0x70000001 + i, "species": s}
       for i, s in enumerate(opp_species)]
print("对手:", ["%08X种=%04X" % (p["catchTime"], p["species"]) for p in opp])

# 1) 旧式 vs 新式（核心保护）禁选
_ct2p = {p["catchTime"]: p for p in my_pets}
pre_cts = pol.select_team(my_pets, [pol.attr_of(s) for s in opp_species], 6)
pre = [_ct2p[c] for c in pre_cts if c in _ct2p]
old_bans = pol.select_bans_v2(opp, pre, 2)
core = max(my_pets, key=lambda p: pol.pet_score(p))
new_bans = pol.select_bans_v2(opp, pre, 2, protect_pets=[core])
print("旧禁选:", ["%08X" % x for x in old_bans])
print("新禁选:", ["%08X" % x for x in new_bans])
assert len(new_bans) == 2 and all(x in [p["catchTime"] for p in opp] for x in new_bans)

# 2) 选人（排除禁选）
picked = pol.select_team_v2(my_pets, [q for q in opp if q["catchTime"] not in new_bans],
                            3, exclude=new_bans)
print("选人:", ["%08X" % x for x in picked])
assert len(picked) == 3, picked
assert not (set(picked) & set(new_bans)), "选了被禁宠物"
assert len(set(picked)) == 3

# 3) 首发
lead = pol.minimax_lead([p for p in my_pets if p["catchTime"] in picked], opp)
print("首发:", "%08X" % lead)
assert lead in picked

# 4) 保护核心时禁选排序确实变化（不一定总变，给出提示）
if old_bans != new_bans:
    print("效果: 核心保护改变了禁选顺序 ✅")
else:
    print("效果: 本样本禁选未变化（对方没有特别克制核心的宠）")

print("SELFTEST PASS")
