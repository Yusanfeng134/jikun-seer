"""阵容预设 / 换精灵：用户设定首发与出战优先级（按精灵名），供 BP 与换人使用。

存储：capture/lineup.json
{
  "6v6": ["帝录天锋", "冰魄·柯尔德", ...],
  "3v3": ["...", ...]
}
"""

from __future__ import annotations

import json
import os

CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "capture", "lineup.json")


def load():
    try:
        with open(CFG, encoding="utf-8") as fh:
            d = json.load(fh)
        return {"6v6": list(d.get("6v6") or []), "3v3": list(d.get("3v3") or [])}
    except Exception:                                # noqa: BLE001
        return {"6v6": [], "3v3": []}


def save(data):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)


def candidates(package_dir="", limit=40):
    """候选精灵名：优先取方案里出现过的精灵；否则取全部精灵里较短名的常见项。"""
    names = []
    try:
        from names import get_names
        nm = get_names()
        if package_dir and os.path.isdir(os.path.join(package_dir, "精灵出招")):
            for f in os.listdir(os.path.join(package_dir, "精灵出招")):
                if f.lower().endswith(".ini"):
                    names.append(f[:-4])
    except Exception:                                # noqa: BLE001
        pass
    if not names:
        try:
            from names import get_names
            nm = get_names()
            for pid, name in list(nm.pets.items())[:2000]:
                if 2 <= len(name) <= 8:
                    names.append(name)
        except Exception:                            # noqa: BLE001
            pass
    return names[:limit]


def order_key(data, mode):
    """返回某模式的优先序列（精灵名列表）。"""
    key = "3v3" if int(mode) == 1 else "6v6"
    return list((data or {}).get(key) or [])


def pick_first(pet_names, data, mode):
    """按用户预设挑首发：返回 pet_names 中命中的第一个。"""
    order = order_key(data, mode)
    idx = {n: i for i, n in enumerate(order)}
    cand = [(idx[n], n) for n in pet_names if n in idx]
    if cand:
        return sorted(cand)[0][1]
    return pet_names[0] if pet_names else None


def rank(pet_names, data, mode):
    """按预设排序（未在预设里的排后面，保持原相对顺序）。"""
    order = order_key(data, mode)
    idx = {n: i for i, n in enumerate(order)}
    return sorted(pet_names, key=lambda n: (idx.get(n, 10 ** 6), pet_names.index(n)))
