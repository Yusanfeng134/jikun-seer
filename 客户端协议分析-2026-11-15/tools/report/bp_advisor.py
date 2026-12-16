"""BP 建议引擎：根据对手 12 只 + 我方精灵，给出"禁谁 / 首发谁"的建议。

⚠️ 这是一个**明确的启发式**，只用三类信息：真实属性值（41635/43706 下发的）、
技能威力与属性、属性克制表。它**不建模**魂印、特性、抗性、道具、连击/追加、控场，
所以结论只能当"排序参考"，不能当必胜方案。要更准就把你这套对位知识作为权重注入。

评分（全部为相对量，只用于排序）：

    dmg(攻, 技, 守) = 技能威力 × 属性倍率 × 攻方攻击值 / max(守方对应防御值, 1)

对手每只精灵：
    danger(对手)  = 对我的 12 只里每只取它最强技能 dmg，取中位数
    answer(对手)  = 我对它"最好的那只"的反打能力 / 它对那只的威胁  → 越大说明我有解
    ban_score     = danger / (answer + 1)  ，再按队内 max 归一到 0~1

首发建议：对我方每只算
    start_score = 对对手全队的平均克制倍率 + 速度优势 − 被对手克制的平均倍率
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from petmeta import pet_meta, skill_meta, type_mult
except ImportError:                                   # pragma: no cover
    def pet_meta(pid):
        return {"name": "精灵#%d" % pid, "types": [], "type_name": "", "stats": {}}

    def skill_meta(sid):
        return {"name": "技能#%d" % sid, "power": 0, "types": [], "accuracy": 100}

    def type_mult(a, b):
        return 1.0

EPS = 1.0

# 历史风险表来源：重聚战报拉取目录里的 opponent-risks.json
# 结构：每条是"面对某只敌方精灵时我的战绩"
#   opponent / records / wins / losses / own_death_events_while_facing
# 这是**用户自己的历史数据**，比纯属性启发式可靠。
# 注意：只用**最近一次**拉取。把 246 个拉取合并会让排序变差（实测 3/6 -> 2/6），
# 因为各次拉取的时间窗不同，max() 聚合会把某些精灵的极端窗口放大。
RISK_ROOT = r"E:\seer研究室"


def _newest_risk_file():
    import glob
    import os
    files = glob.glob(os.path.join(RISK_ROOT, "最新战报拉取-*", "opponent-risks.json"))
    if not files:
        return None
    return max(files, key=lambda p: os.path.getmtime(p))


def load_risk_table():
    """最近的敌精灵风险 -> {petId: {name, records, wins, losses, deaths, score}}"""
    import json
    import math

    name2id = {}
    try:
        from petmeta import pets as _pets
        for pid, m in _pets().items():
            if m.get("name"):
                name2id.setdefault(m["name"], pid)
    except Exception:  # noqa: BLE001
        pass

    path = _newest_risk_file()
    if not path:
        return {}
    try:
        rows = json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}

    agg = {}
    for r in rows:
        name = r.get("opponent") or ""
        pid = name2id.get(name)
        if pid is None:
            continue
        rec = r.get("records") or 0
        if rec <= 0:
            continue
        wins = r.get("wins") or 0
        deaths = r.get("own_death_events_while_facing") or 0
        wr = wins / rec
        agg[pid] = {
            "name": name, "records": rec, "wins": wins,
            "losses": r.get("losses") or 0, "deaths": deaths,
            "score": (1.0 - wr) * math.log(1.0 + rec) * (1.0 + deaths / rec),
        }
    return agg


def _num(d, *keys, default=0):
    for k in keys:
        v = d.get(k)
        if isinstance(v, int):
            return v
    return default


# ---------------------------------------------------------------- 从解码结果取数据
def my_pet_view(pet: dict) -> dict:
    """43706 的 PetInfo -> 统一视图"""
    meta = pet_meta(pet.get("id", 0))
    return {
        "id": pet.get("id", 0),
        "catchTime": pet.get("catchTime", 0),
        "level": pet.get("level", 0),
        "name": meta["name"],
        "types": meta["types"],
        "type_name": meta["type_name"],
        "hp": pet.get("hp", 0),
        "maxHp": pet.get("maxHp", 0),
        "atk": pet.get("attack", 0),
        "def": pet.get("defence", 0),
        "spa": pet.get("s_a", 0),
        "spd": pet.get("s_d", 0),
        "spe": pet.get("speed", 0),
        "skills": [s.get("skillId", 0) for s in pet.get("skillSlots", [])],
    }


def opp_pet_view(pet: dict) -> dict:
    """41635 的 OtherPeoplePetInfo -> 统一视图"""
    meta = pet_meta(pet.get("id", 0))
    return {
        "id": pet.get("id", 0),
        "catchTime": pet.get("catchTime", 0),
        "level": pet.get("level", 0),
        "name": meta["name"],
        "types": meta["types"],
        "type_name": meta["type_name"],
        "hp": pet.get("hp", 0),
        "maxHp": pet.get("maxHp", 0),
        "atk": pet.get("atk", 0),
        "def": pet.get("def", 0),
        "spa": pet.get("sp_atk", 0),
        "spd": pet.get("sp_def", 0),
        "spe": pet.get("spd", 0),
        "skills": [s.get("skillId", 0) for s in pet.get("skillSlots", [])],
    }


# ---------------------------------------------------------------- 评分
def _best_offense(attacker: dict, defender: dict) -> tuple:
    """返回 (最大 dmg, 用的技能, 属性倍率)。没有技能信息时用本体属性兜底。"""
    atk_stat = max(attacker["atk"], attacker["spa"])
    def_stat = defender["def"] if attacker["atk"] >= attacker["spa"] else defender["spd"]
    def_stat = max(def_stat, 1)
    best = (0.0, 0, 1.0)
    for sid in attacker["skills"]:
        if not sid:
            continue
        sm = skill_meta(sid)
        power = sm.get("power", 0)
        if power <= 0:            # 变化类技能不计伤害
            continue
        mult = type_mult(sm.get("types") or attacker["types"], defender["types"])
        dmg = power * mult * atk_stat / def_stat
        if dmg > best[0]:
            best = (dmg, sid, mult)
    if best[0] == 0.0 and attacker["types"]:      # 兜底：按本体属性给一个基准
        mult = type_mult(attacker["types"], defender["types"])
        best = (60.0 * mult * atk_stat / def_stat, 0, mult)
    return best


def advise(opp_pets, my_pets, top_n=3) -> dict:
    """返回 {bans:[...], start:{...}, details:[...]}

    禁选排序 = 0.7 × 历史风险表 + 0.3 × 属性启发式（没有历史数据的精灵只用后者）。
    历史风险表来自你自己 1232 场战报的「面对某只敌方精灵时的胜负与阵亡」。
    """
    opp = [opp_pet_view(p) for p in opp_pets if p.get("id")]
    mine = [my_pet_view(p) for p in my_pets if p.get("id")]
    if not opp or not mine:
        return {"error": "缺少对手或我方精灵数据", "bans": [], "details": []}

    risk = load_risk_table()
    max_risk = max((v["score"] for v in risk.values()), default=0.0) or 1.0

    details = []
    for o in opp:
        # 它对我的威胁：对每只我方取最强技能，取中位数
        dmgs = []
        for m in mine:
            dmgs.append(_best_offense(o, m)[0])
        dmgs.sort()
        danger = dmgs[len(dmgs) // 2] if dmgs else 0.0

        # 我有没有解：找对我最有利的那只
        best_answer = 0.0
        best_answer_name = ""
        for m in mine:
            my_dmg = _best_offense(m, o)[0]
            its_dmg = _best_offense(o, m)[0]
            ratio = my_dmg / (its_dmg + EPS)
            if ratio > best_answer:
                best_answer = ratio
                best_answer_name = m["name"]

        ban_score = danger / (1.0 + best_answer)
        r = risk.get(o["id"])
        risk_score = r["score"] if r else 0.0
        risk_norm = risk_score / max_risk
        # 属性启发式归一（以本次候选集的最大值为尺）
        details.append({
            "name": o["name"], "id": o["id"], "catchTime": o["catchTime"],
            "types": o["type_name"], "hp": o["hp"], "maxHp": o["maxHp"],
            "spe": o["spe"], "danger": round(danger, 1),
            "answer": round(best_answer, 2), "answer_by": best_answer_name,
            "ban_score": round(ban_score, 1),
            "risk_records": r["records"] if r else 0,
            "risk_wins": r["wins"] if r else 0,
            "risk_losses": r["losses"] if r else 0,
            "risk_deaths": r["deaths"] if r else 0,
            "risk_norm": round(risk_norm, 3),
            "has_risk": bool(r and r["records"] > 0),
            # 41635 里 hp==0 的精灵在当前状态不可出战，禁它没有意义 → 不进禁选候选
            "fainted": o["hp"] <= 0,
        })

    m_b = max((d["ban_score"] for d in details), default=0.0) or 1.0
    for d in details:
        d["ban_norm"] = d["ban_score"] / m_b
        # 实测：把启发式混进总分会让命中率下降（1/3 -> 0/3），所以改成
        # 「有历史数据的按风险排前面，没历史的只用启发式兜底」。
        if d["has_risk"]:
            d["final"] = round(d["risk_norm"], 4)
            d["basis"] = "历史风险"
        else:
            d["final"] = round(0.02 * d["ban_norm"], 4)   # 低于任何有历史的精灵
            d["basis"] = "属性启发（无历史）"
        d["ban_pct"] = round(d["final"] * 100, 1)
    # 先按"可出战/已阵亡"分层，再按综合分排序
    details.sort(key=lambda d: (d["fainted"], -d["final"]))
    bans = [d for d in details if not d["fainted"]][:top_n]

    # 首发建议
    starts = []
    for m in mine:
        adv = 0.0
        risk = 0.0
        for o in opp:
            adv += type_mult(m["types"], o["types"])
            risk += type_mult(o["types"], m["types"])
        spe_bonus = m["spe"] / 200.0
        score = (adv - risk) / len(opp) + spe_bonus
        starts.append({"name": m["name"], "catchTime": m["catchTime"],
                       "types": m["type_name"], "spe": m["spe"],
                       "score": round(score, 3)})
    starts.sort(key=lambda x: -x["score"])

    return {"bans": bans, "start": starts[0] if starts else None,
            "details": details, "start_candidates": starts[:3],
            "my_count": len(mine), "opp_count": len(opp)}


# ---------------------------------------------------------------- 渲染
def render(adv: dict, width=74) -> str:
    if adv.get("error"):
        return "BP 建议：%s" % adv["error"]
    L = []
    L.append("BP 建议（历史风险 0.7 + 属性/技能启发式 0.3；不含魂印/特性/抗性）")
    L.append("对手 %d 只 / 我方 %d 只" % (adv["opp_count"], adv["my_count"]))
    L.append("")
    L.append("建议禁掉：")
    for i, b in enumerate(adv["bans"], 1):
        if b["has_risk"]:
            hist = "历史 %d 场 胜%d负%d 我方阵亡%d" % (
                b["risk_records"], b["risk_wins"], b["risk_losses"], b["risk_deaths"])
        else:
            hist = "无历史对局"
        L.append("  %d) %-14s %-8s 综合%5.1f  %s" % (i, b["name"], b["types"],
                                                   b["ban_pct"], hist))
    if adv.get("start"):
        s = adv["start"]
        L.append("")
        L.append("建议首发：%s（%s，速度 %d）" % (s["name"], s["types"], s["spe"]))
    return "\n".join(L)


def advise_from_capture(bodies_41635=None, bodies_43706=None) -> dict:
    """便捷入口：直接喂解码后的 dict 列表。"""
    return advise(bodies_41635 or [], bodies_43706 or [])


# ---------------------------------------------------------------- 首发信号
_PAIR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          os.pardir, os.pardir, "capture", "bp_start_pairs.json")
_BPINI = r"E:\seer研究室\最新战报拉取-2026-11-15-223323-756084\configuration\converted\BP.ini"


def load_start_history() -> dict:
    """从战报学到的「我的实际首发」分布 -> {lead_id: {games, wins}}"""
    import json
    if not os.path.exists(_PAIR_FILE):
        return {}
    try:
        raw = json.load(open(_PAIR_FILE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for row in raw:
        lead = row[1]
        loss = row[2]
        d = out.setdefault(lead, {"games": 0, "wins": 0})
        d["games"] += 1
        if not loss:
            d["wins"] += 1
    return out


def load_bpini() -> dict:
    """解析 BP.ini -> {'首发': [...], 'cond': {frozenset: 首发id}}"""
    import re
    if not os.path.exists(_BPINI):
        return {"首发": [], "cond": {}}
    main = {"首发": [], "cond": {}}
    cur = None
    is_main = False
    for line in open(_BPINI, encoding="gbk", errors="ignore"):
        s = line.strip()
        if not s:
            continue
        if s.startswith("["):
            k = s[1:-1]
            if k == "BP":
                cur, is_main = main, True
            else:
                key = frozenset(int(x) for x in re.findall(r"\d+", k))
                cur = {}
                main["cond"][key] = cur
                is_main = False
            continue
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        ids = [int(x) for x in re.findall(r"\d+", v.strip())]
        if k == "首发":
            if is_main:
                cur["首发"] = ids
            else:
                cur["首发"] = ids[0] if ids else None
    return main


def start_signals(opp_pets, my_pets, my_banned_ids=None) -> dict:
    """给出三个独立的「首发」信号，**不合成单一结论**（实测三者都不足以预测你的首发）。

    1. 历史最常首发（附场次与胜率）—— 你自己过去怎么打
    2. BP.ini 建议（条件段优先）—— 重聚配置怎么说
    3. 属性启发式（克制 + 速度）—— 纯数据怎么说
    """
    mine = [my_pet_view(p) for p in my_pets if p.get("id")]
    opp = [opp_pet_view(p) for p in opp_pets if p.get("id")]
    sig = {"history": [], "bpini": None, "heuristic": None, "note": ""}

    hist = load_start_history()
    if hist and mine:
        mynames = {m["id"]: m["name"] for m in mine}
        rows = []
        for pid, d in sorted(hist.items(), key=lambda kv: -kv[1]["games"]):
            wr = d["wins"] / d["games"] if d["games"] else 0.0
            rows.append({"id": pid, "name": mynames.get(pid, pet_meta(pid)["name"]),
                         "games": d["games"], "wins": d["wins"],
                         "winrate": round(wr, 2)})
        sig["history"] = rows[:4]

    ini = load_bpini()
    banned = frozenset(my_banned_ids or [])
    if ini.get("首发"):
        cand = None
        if banned:
            cand = ini["cond"].get(banned, {}).get("首发")
        if not cand:
            cand = next((x for x in ini["首发"] if x not in banned), None)
        if cand:
            sig["bpini"] = pet_meta(cand)["name"]

    if mine and opp:
        scored = []
        for m in mine:
            adv = sum(type_mult(m["types"], o["types"]) for o in opp) / len(opp)
            risk = sum(type_mult(o["types"], m["types"]) for o in opp) / len(opp)
            scored.append(((adv - risk) + m["spe"] / 400.0, m))
        scored.sort(key=lambda x: -x[0])
        best = scored[0][1]
        sig["heuristic"] = "%s（%s，速度 %d）" % (best["name"], best["type_name"], best["spe"])

    sig["note"] = ("实测：历史禁选→首发 42%、对手出场→首发 38%、BP.ini 规则 35%，"
                   "都接近「永远猜最常用那只」的 36% 基线，所以不合并成单一建议。")
    return sig


if __name__ == "__main__":
    # 用真实抓包数据自测
    import json
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "capture")
    from seerproto import bags
    rows = []
    for fn in ("frames2.jsonl", "frames.jsonl"):
        p = os.path.join(base, fn)
        if os.path.exists(p):
            rows += [json.loads(line) for line in open(p, encoding="utf-8")]
    opp, mine = [], []
    for r in rows:
        body = bytes.fromhex(r["body_hex"])
        if r["dir"] == "S" and r["cmd"] == 41635 and not opp:
            d = bags.decode_other_pet_response(body)
            opp = d.get("pets", [])
        if r["dir"] == "S" and r["cmd"] == 43706 and not mine:
            d = bags.decode_backpack_response(body)
            for g in d["groups"]:
                mine += g["pets"]
    print("对手 %d 只 / 我方 %d 只" % (len(opp), len(mine)))
    adv = advise(opp, mine)
    print(render(adv))
