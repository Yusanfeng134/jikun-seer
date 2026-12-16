# -*- coding: utf-8 -*-
"""技能效果库（基础数据）：解析 seer_cfg/json/moves.ini + skill_effect.ini。

提供结构化技能信息与效果标签，供 AI 决策/后台分析使用：
- 技能基础：名称/威力/属性/类别/先制/命中/必中/连击
- 效果链：SideEffect 引用的效果 ID → skill_effect.ini 的中文描述与 tag
- 派生标签：先制/必中/连击/攻击/属性/恢复/吸血/异常/控制/强化/弱化/
            免疫/消强/反弹/护盾/固伤/回复PP/换宠/追击/暴击 等

用法：
    import skill_effects as SK
    SK.get(36635)          # {"name": "瓏啸·绛", ...}
    SK.tags(36635)         # {"攻击", "先制", ...}
    SK.has(36635, "先制")
    SK.build_cache()       # 生成缓存 JSON，返回统计

缓存：CP.WORK/skill_effects.json（首次解析后自动写入）
"""
import json
import os
import re

import client_paths as CP

_MOVE_CACHE = None
_EFFECT_CACHE = None
_COMPILED = None

_CAT_NAMES = {"1": "物理", "2": "特殊", "3": "属性", "4": "属性"}
_TYPE_NAMES = {}


def _seer_json_dir():
    for p in (getattr(CP, "SEER_JSON", ""),
              os.path.join(getattr(CP, "DATA", ""), "seer_cfg", "json"),
              os.path.join(getattr(CP, "RES", ""), "data", "seer_cfg", "json")):
        if p and os.path.isfile(os.path.join(str(p), "moves.ini")):
            return str(p)
    return ""


def _parse_ini(path):
    """解析 GBK ini 为 {id: {field: value}}（moves.ini 格式）。"""
    out = {}
    try:
        with open(path, "rb") as stream:
            raw = stream.read()
        try:
            txt = raw.decode("gbk")
        except UnicodeDecodeError:
            txt = raw.decode("utf-8", "replace")
    except OSError:
        return out
    cur = None
    buf = {}
    for line in txt.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            if cur is not None and buf:
                out[cur] = buf
            cur = line[1:-1]
            buf = {}
        elif "=" in line and cur is not None:
            k, _, v = line.partition("=")
            buf[k.strip()] = v.strip()
    if cur is not None and buf:
        out[cur] = buf
    return out


def _load_types():
    global _TYPE_NAMES
    d = _seer_json_dir()
    if not d:
        return
    for eid, f in _parse_ini(os.path.join(d, "skillTypes.ini")).items():
        if f.get("Name"):
            _TYPE_NAMES[eid] = f["Name"]


def load_moves():
    global _MOVE_CACHE
    if _MOVE_CACHE is not None:
        return _MOVE_CACHE
    d = _seer_json_dir()
    _MOVE_CACHE = _parse_ini(os.path.join(d, "moves.ini")) if d else {}
    _load_types()
    return _MOVE_CACHE


def load_effects():
    global _EFFECT_CACHE
    if _EFFECT_CACHE is not None:
        return _EFFECT_CACHE
    d = _seer_json_dir()
    _EFFECT_CACHE = _parse_ini(os.path.join(d, "skill_effect.ini")) if d else {}
    return _EFFECT_CACHE


# 关键字 → 标签（按顺序匹配效果描述）
_EFFECT_RULES = (
    (re.compile(r"先制|优先出手"), "先制"),
    (re.compile(r"恢复.*(体力|HP)|回复.*体力"), "恢复"),
    (re.compile(r"损伤|伤害.*恢复|吸取"), "吸血"),
    (re.compile(r"中毒|烧伤|冻伤|麻痹|睡眠|冰冻|害怕|疲惫|瘫痪|混乱|石化|"
                r"诅咒|寄生|流血|灼伤"), "异常"),
    (re.compile(r"命中.*下降|闪避.*下降|速度.*下降|攻击.*下降|防御.*下降|"
                r"特攻.*下降|特防.*下降|弱化"), "弱化"),
    (re.compile(r"攻击.*提升|防御.*提升|特攻.*提升|特防.*提升|速度.*提升|"
                r"命中.*提升|强化"), "强化"),
    (re.compile(r"免疫|无效|不受.*影响|抵挡"), "免疫"),
    (re.compile(r"消除.*(强化|能力提升)|清除.*强化"), "消强"),
    (re.compile(r"反弹|反伤|返回.*伤害"), "反弹"),
    (re.compile(r"护盾|护罩|抵挡.*伤害"), "护盾"),
    (re.compile(r"固定伤害|造成.*点伤害"), "固伤"),
    (re.compile(r"PP.*回复|恢复.*PP"), "回复PP"),
    (re.compile(r"强制.*交换|交换.*宠物|驱逐"), "换宠"),
    (re.compile(r"追加|追击"), "追击"),
    (re.compile(r"暴击"), "暴击"),
    (re.compile(r"控制|无法行动|不能行动"), "控制"),
)


def _effect_tags(desc, tag_fields):
    tags = set()
    for t in tag_fields:
        t = (t or "").strip()
        if t:
            tags.add(t)
    for pat, tag in _EFFECT_RULES:
        if desc and pat.search(desc):
            tags.add(tag)
    return tags


def _num(v, default=0):
    try:
        return int(str(v).strip() or default)
    except (TypeError, ValueError):
        return default


def _skill_record(mid, f, effects):
    name = f.get("name") or ""
    power = _num(f.get("power"))
    cat = str(_num(f.get("Category")))
    typ = str(_num(f.get("Type")))
    prio = _num(f.get("Priority"))
    acc = _num(f.get("Accuracy"), 100)
    must = _num(f.get("MustHit"))
    atk_num = _num(f.get("AtkNum"))
    side_ids = [x for x in re.split(r"[\s,]+", (f.get("SideEffect") or "").strip())
                if x.isdigit()]
    effs = []
    tags = set()
    for sid in side_ids:
        ef = effects.get(sid) or {}
        info = ef.get("info") or ""
        etags = _effect_tags(info, (ef.get("tagA"), ef.get("tagB"), ef.get("tagC")))
        effs.append({"id": int(sid), "info": info[:120],
                     "tags": sorted(etags)})
        tags |= etags
    if power > 0:
        tags.add("攻击")
        if cat in ("1", "2"):
            tags.add(_CAT_NAMES.get(cat, "攻击"))
    else:
        tags.add("属性")
    if prio > 0:
        tags.add("先制")
    elif prio < 0:
        tags.add("后制")
    if must == 1:
        tags.add("必中")
    if atk_num > 1:
        tags.add("连击")
    return {
        "id": mid,
        "name": name,
        "power": power,
        "category": cat,
        "category_name": _CAT_NAMES.get(cat, cat),
        "type": typ,
        "type_name": _TYPE_NAMES.get(typ, typ),
        "priority": prio,
        "accuracy": acc,
        "musthit": bool(must),
        "atk_num": atk_num,
        "effect_ids": [int(x) for x in side_ids],
        "effects": effs,
        "tags": sorted(tags),
    }


def _cache_path():
    try:
        return os.path.join(str(CP.WORK), "skill_effects.json")
    except Exception:                  # noqa: BLE001
        return ""


def build(force=False):
    """构建并缓存技能库，返回 {moves, effects, path, size}。"""
    global _COMPILED
    moves = load_moves()
    effects = load_effects()
    compiled = {}
    for mid, f in moves.items():
        compiled[mid] = _skill_record(mid, f, effects)
    _COMPILED = compiled
    path = _cache_path()
    try:
        if path:
            data = {"moves": compiled,
                    "effects": {k: {"info": (v.get("info") or "")[:160],
                                    "tagA": v.get("tagA") or "",
                                    "tagB": v.get("tagB") or "",
                                    "tagC": v.get("tagC") or ""}
                                for k, v in effects.items()},
                    "types": _TYPE_NAMES}
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            size = os.path.getsize(path)
        else:
            size = 0
    except Exception:                  # noqa: BLE001
        size = 0
    tagged = sum(1 for v in compiled.values() if v.get("tags"))
    return {"moves": len(compiled), "effects": len(effects),
            "tagged": tagged, "path": path, "size": size}


def _ensure():
    global _COMPILED
    if _COMPILED is not None:
        return
    path = _cache_path()
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
            _COMPILED = data.get("moves") or {}
            return
        except Exception:              # noqa: BLE001
            pass
    build()


def get(move_id):
    _ensure()
    try:
        return _COMPILED.get(str(int(move_id)))
    except (TypeError, ValueError):
        return None


def tags(move_id):
    rec = get(move_id)
    return set(rec.get("tags") or []) if rec else set()


def has(move_id, tag):
    return tag in tags(move_id)


def priority(move_id):
    rec = get(move_id)
    return int(rec.get("priority") or 0) if rec else 0


def is_attack(move_id):
    rec = get(move_id)
    return bool(rec and (rec.get("power") or 0) > 0)


def search(q, limit=50):
    _ensure()
    q = (q or "").strip()
    out = []
    for mid, rec in _COMPILED.items():
        if q and q not in (rec.get("name") or "") and q not in mid:
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    return out


def tags_of(move_ids):
    s = set()
    for m in move_ids:
        s |= tags(m)
    return s


if __name__ == "__main__":
    print(build(force=True))
