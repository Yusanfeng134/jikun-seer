"""精灵/技能/属性克制 的元数据（读 重聚 客户端 ini）。

数据源 `E:\\seer研究室\\seer_cfg\\json\\`：
  skillTypes.ini     : 属性 id -> 名字（1=草 … 223=神灵；含"草 超能"这类双属性名）
  typesRelation.ini  : 攻击方属性 -> {防守方属性: 倍率}
  monsters_pro.ini   : 精灵 id -> Name / Type(id) / 种族值(体力 物攻 物防 特攻 特防 速度) / Skills
  moves.ini          : 技能 id -> name / power / Category / Type(id) / Accuracy / Priority

ini 是 GBK 编码。
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

CFG = r"E:\seer研究室\seer_cfg\json"

_SECTION = re.compile(r"^\[([^\]]+)\]\s*$")


def _read(path):
    try:
        return open(path, "rb").read().decode("gbk", "ignore")
    except OSError:
        return ""


def _sections(path):
    """返回 [(section_name, {k: v})]（保持文件顺序）"""
    out = []
    cur = None
    for line in _read(path).splitlines():
        line = line.strip()
        if not line:
            continue
        m = _SECTION.match(line)
        if m:
            cur = {}
            out.append((m.group(1), cur))
            continue
        if cur is None or "=" not in line:
            continue
        k, _, v = line.partition("=")
        cur[k.strip()] = v.strip()
    return out


# ---------------------------------------------------------------- 属性
@lru_cache(maxsize=1)
def type_names() -> dict:
    """{typeId(int): 名字}"""
    d = {}
    for sec, kv in _sections(os.path.join(CFG, "skillTypes.ini")):
        try:
            d[int(sec)] = kv.get("Name", "")
        except ValueError:
            continue
    return d


@lru_cache(maxsize=1)
def type_chart() -> dict:
    """{攻击属性名: {防守属性名: 倍率}}"""
    chart = {}
    for sec, kv in _sections(os.path.join(CFG, "typesRelation.ini")):
        row = {}
        for k, v in kv.items():
            try:
                row[k] = float(v)
            except ValueError:
                continue
        chart[sec] = row
    return chart


def type_mult(attacker_types, defender_types) -> float:
    """双属性取乘积；缺表时按 1.0（中性）处理。"""
    mult = 1.0
    chart = type_chart()
    for a in attacker_types:
        row = chart.get(a)
        if not row:
            continue
        for d in defender_types:
            mult *= row.get(d, 1.0)
    return mult


def split_types(name: str):
    """'草 超能' -> ['草','超能']；'神灵' -> ['神灵']"""
    if not name:
        return []
    return [x for x in name.split() if x]


# ---------------------------------------------------------------- 精灵
@lru_cache(maxsize=1)
def pets() -> dict:
    """{petId: {name, type_id, types[], stats{}, skills[]}}"""
    d = {}
    for sec, kv in _sections(os.path.join(CFG, "monsters_pro.ini")):
        try:
            pid = int(sec)
        except ValueError:
            continue
        tname = type_names().get(_int(kv.get("Type")), "")
        d[pid] = {
            "name": kv.get("Name", ""),
            "type_id": _int(kv.get("Type")),
            "types": split_types(tname),
            "type_name": tname,
            "stats": {
                "hp": _int(kv.get("体力")),
                "atk": _int(kv.get("物攻")),
                "def": _int(kv.get("物防")),
                "spa": _int(kv.get("特攻")),
                "spd": _int(kv.get("特防")),
                "spe": _int(kv.get("速度")),
            },
            "skills": [int(x) for x in re.findall(r"\d+", kv.get("Skills", ""))],
        }
    return d


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 技能
@lru_cache(maxsize=1)
def skills() -> dict:
    """{skillId: {name, power, category, type_id, types[], accuracy, priority}}"""
    d = {}
    tn = type_names()
    tname_by_skill = {}
    for sec, kv in _sections(os.path.join(CFG, "moves.ini")):
        try:
            sid = int(sec)
        except ValueError:
            continue
        tid = _int(kv.get("Type"))
        tname = tn.get(tid, "")
        d[sid] = {
            "name": kv.get("name", ""),
            "power": _int(kv.get("power")),
            "category": _int(kv.get("Category")),
            "type_id": tid,
            "types": split_types(tname),
            "type_name": tname,
            "accuracy": _int(kv.get("Accuracy")) or 100,
            "priority": _int(kv.get("Priority")),
        }
        tname_by_skill[sid] = tname
    return d


# ---------------------------------------------------------------- 便捷
def pet_meta(pid: int) -> dict:
    return pets().get(pid, {"name": "精灵#%d" % pid, "types": [], "type_name": "",
                            "stats": {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0},
                            "skills": []})


def skill_meta(sid: int) -> dict:
    return skills().get(sid, {"name": "技能#%d" % sid, "power": 0, "category": 0,
                              "types": [], "type_name": "", "accuracy": 100, "priority": 0})


def stats_report() -> dict:
    return {"types": len(type_names()), "chart_rows": len(type_chart()),
            "pets": len(pets()), "skills": len(skills())}


if __name__ == "__main__":
    print(stats_report())
    for pid in (5000, 3550, 4186):
        m = pet_meta(pid)
        print(" ", pid, m["name"], m["type_name"], m["stats"], "技能数", len(m["skills"]))
    for sid in (31143, 29047):
        s = skill_meta(sid)
        print(" ", sid, s["name"], s["type_name"], "威力", s["power"])
    print("  克制: 神灵->圣灵", type_mult(["神灵"], ["圣灵"]),
          " 草->水", type_mult(["草"], ["水"]))


_SIDEEFFECT_INI = os.path.join(CFG, "SideEffects.ini")


@lru_cache(maxsize=1)
def effects() -> dict:
    """{effectId: 中文描述}（读 SideEffects.ini 的 des= 字段）"""
    out = {}
    for sec, kv in _sections(_SIDEEFFECT_INI):
        try:
            eid = int(sec)
        except ValueError:
            continue
        desc = kv.get("des") or kv.get("info") or ""
        if desc:
            out[eid] = desc
    return out


def effect_name(eid: int) -> str:
    d = effects().get(eid)
    if d:
        return d
    return "buff#%d" % eid
