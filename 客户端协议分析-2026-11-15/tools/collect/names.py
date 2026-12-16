"""技能名 / 精灵名查询（数据来自重聚数据包 seer_cfg/json）。

moves.ini     : [技能ID] name=<GBK> ...
Monsters2.ini : [精灵ID] Name=<GBK> ...
首次解析后缓存为 JSON，加速后续加载。
"""

from __future__ import annotations
import paths  # noqa: E402

import json
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
CFG_JSON = r"E:\seer研究室\seer_cfg\json"
CACHE = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "capture", "name_cache.json")

_SECTION = re.compile(r"^\[(\d+)\]\s*$")
_NAME = re.compile(r"^(?:name|Name)\s*=\s*(.*)$")
_SKILLS = re.compile(r"^(?:Skills|skills)\s*=\s*(.+)$")


def _parse_pet_skills(path, encoding="gbk"):
    """返回 {pet_id: set(skill_ids)} 与 {skill_id: [pet_id...]}。"""
    pet_skills = {}
    rev = {}
    cur = None
    try:
        with open(path, encoding=encoding, errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                m = _SECTION.match(line)
                if m:
                    cur = int(m.group(1))
                    continue
                if cur is not None:
                    m2 = _SKILLS.match(line)
                    if m2:
                        ids = []
                        for tok in re.split(r"[,;\s]+", m2.group(1).strip()):
                            if tok.isdigit():
                                ids.append(int(tok))
                        if ids:
                            pet_skills[cur] = set(ids)
                            for sid in ids:
                                rev.setdefault(sid, []).append(cur)
                        cur = None
    except OSError:
        pass
    return pet_skills, rev


def _parse_ini(path, encoding="gbk"):
    out = {}
    cur = None
    try:
        with open(path, encoding=encoding, errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                m = _SECTION.match(line)
                if m:
                    cur = int(m.group(1))
                    continue
                if cur is not None:
                    m2 = _NAME.match(line)
                    if m2:
                        out[cur] = m2.group(1).strip()
                        cur = None
    except OSError:
        pass
    return out


class Names:
    def __init__(self, cache=CACHE):
        self.skills = {}
        self.pets = {}
        self.cache = cache
        if cache and os.path.exists(cache):
            try:
                data = json.load(open(cache, encoding="utf-8"))
                self.skills = {int(k): v for k, v in data.get("skills", {}).items()}
                self.pets = {int(k): v for k, v in data.get("pets", {}).items()}
                self.pet_skills, self.skill_owners = _parse_pet_skills(
                    os.path.join(CFG_JSON, "Monsters2.ini"))
                if self.skills and self.pets:
                    return
            except Exception:                            # noqa: BLE001
                pass
        self.skills = _parse_ini(os.path.join(CFG_JSON, "moves.ini"))
        self.pets = _parse_ini(os.path.join(CFG_JSON, "Monsters2.ini"))
        self.pet_skills, self.skill_owners = _parse_pet_skills(
            os.path.join(CFG_JSON, "Monsters2.ini"))
        self._save()

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.cache), exist_ok=True)
            json.dump({"skills": {str(k): v for k, v in self.skills.items()},
                       "pets": {str(k): v for k, v in self.pets.items()}},
                      open(self.cache, "w", encoding="utf-8"), ensure_ascii=False)
        except OSError:
            pass

    def skill(self, sid):
        return self.skills.get(int(sid)) or ("技能%d" % int(sid))

    def pet_by_skills(self, skill_ids, min_hits=2):
        """用技能列表猜精灵ID：统计候选精灵命中的技能数，取最高者。"""
        if not skill_ids:
            return None
        score = {}
        for sid in skill_ids:
            for pid in self.skill_owners.get(int(sid), ()):
                score[pid] = score.get(pid, 0) + 1
        if not score:
            return None
        best = max(score.items(), key=lambda kv: (kv[1], -kv[0]))
        return best[0] if best[1] >= min_hits else None

    def pet_by_skills_exact(self, skill_ids):
        """严格识别：候选精灵的技能集合必须包含全部观测技能，取技能数最少者。"""
        obs = {int(x) for x in (skill_ids or []) if x}
        if len(obs) < 3:
            return None
        cands = []
        for sid in obs:
            for pid in self.skill_owners.get(int(sid), ()):
                cands.append(pid)
        if not cands:
            return None
        best = None
        seen = set()
        for pid in cands:
            if pid in seen:
                continue
            seen.add(pid)
            have = self.pet_skills.get(pid) or set()
            if not obs.issubset(have):
                continue
            size = len(have)
            if best is None or size < best[1]:
                best = (pid, size)
        return best[0] if best else None

    def pet(self, pid):
        return self.pets.get(int(pid)) or ("精灵%d" % int(pid))


_INSTANCE = None


def get_names():
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = Names()
    return _INSTANCE


if __name__ == "__main__":
    n = get_names()
    print("技能数:", len(n.skills), "精灵数:", len(n.pets))
    for sid in (28973, 38624, 38625):
        print("  skill", sid, "=", n.skill(sid))
    for pid in (1, 70, 100):
        print("  pet", pid, "=", n.pet(pid))
