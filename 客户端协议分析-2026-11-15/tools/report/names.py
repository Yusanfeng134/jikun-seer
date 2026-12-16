"""精灵 / 技能 ID → 名字 解析（读 重聚 客户端的 ini 配置）。

数据源：`E:\\seer研究室\\seer_cfg\\json\\`
  monsters_pro.ini : [petId] Name=...  Type=... Skills=...
  Monsters2.ini    : [petId] Name=...
  moves.ini        : [skillId] name=... pp=... power=...

这些 ini 是 ANSI/GBK 编码，按 gbk 解码（失败则忽略坏字节）。
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

CFG_DIRS = [
    r"E:\seer研究室\seer_cfg\json",
    r"E:\seer研究室\seer_cfg\data",
]

_SECTION = re.compile(r"^\[(\d+)\]\s*$")


def _parse_ini(path, name_keys=("Name", "name")):
    """返回 {int_id: {"name": str, ...}}"""
    out = {}
    cur = None
    try:
        raw = open(path, "rb").read()
    except OSError:
        return out
    text = raw.decode("gbk", "ignore")
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _SECTION.match(line)
        if m:
            cur = int(m.group(1))
            out.setdefault(cur, {})
            continue
        if cur is None or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip()
        if k in name_keys:
            out[cur]["name"] = v
        elif k.lower() == "skills":
            out[cur]["skills"] = [int(x) for x in re.findall(r"\d+", v)]
    return out


@lru_cache(maxsize=1)
def pet_names() -> dict:
    """{petId: 名字}"""
    merged = {}
    for d in CFG_DIRS:
        for fn in ("Monsters2.ini", "monsters_pro.ini"):
            p = os.path.join(d, fn)
            for k, v in _parse_ini(p).items():
                if v.get("name"):
                    merged[k] = v["name"]
    return merged


@lru_cache(maxsize=1)
def pet_skills() -> dict:
    """{petId: [skillId,...]}"""
    out = {}
    for d in CFG_DIRS:
        p = os.path.join(d, "monsters_pro.ini")
        for k, v in _parse_ini(p).items():
            if v.get("skills"):
                out[k] = v["skills"]
    return out


@lru_cache(maxsize=1)
def skill_names() -> dict:
    """{skillId: 名字}"""
    merged = {}
    for d in CFG_DIRS:
        p = os.path.join(d, "moves.ini")
        for k, v in _parse_ini(p).items():
            if v.get("name"):
                merged[k] = v["name"]
    return merged


def pet_name(pid: int) -> str:
    n = pet_names().get(pid)
    return n if n else ("精灵#%d" % pid)


def skill_name(sid: int) -> str:
    if sid == 0:
        return "（无技能/普攻）"
    n = skill_names().get(sid)
    return n if n else ("技能#%d" % sid)


def stats() -> dict:
    return {"pet_names": len(pet_names()), "skill_names": len(skill_names()),
            "pet_skills": len(pet_skills())}


if __name__ == "__main__":
    print(stats())
    for pid in (5000, 3550, 4186, 4125, 3577):
        print(" ", pid, "->", pet_name(pid))
    for sid in (29047, 29048, 37913, 31577, 25898):
        print(" ", sid, "->", skill_name(sid))
