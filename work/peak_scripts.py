# -*- coding: utf-8 -*-
"""重聚风格「5 表出招脚本」加载器（自研客户端脚本引擎）。

脚本目录结构（兼容重聚 seer_cfg/Peak/<方案名>/）：
    meta.ini             可选
    BP.ini               可选：禁用/首发/出战
    切换.ini             死亡切换/主动切换 优先级
    精灵出招/<精灵名>.ini  每只精灵 5 张表

精灵 ini 格式（实际重聚转换包格式）：
    [循环]
    技能=31143 25679 31140 31142
    2987=31143 25679 31142
    ...
    [登场] / [击杀] / [中切登场] / [死切登场]

Token 说明：
    - 数字：技能 ID（重聚转换包直接写技能 ID）；
    - 1~5：技能槽号（旧规范 v1.0 写法，按精灵技能列表映射）；
    - 切走 / 特判切走：换人；
    - hp / pp：道具（回血/回 PP，默认未启用）。
"""
import os
import re


def _read_text(path):
    raw = open(path, "rb").read()
    for enc in ("gbk", "utf-8", "utf-8-sig"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk", errors="replace")


def _parse_ini(text):
    """返回 [(section, [(key, value), ...]), ...]，保持顺序。"""
    out = []
    cur = None
    vals = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        m = re.match(r"^\[(.+?)\]$", s)
        if m:
            if cur is not None:
                out.append((cur, vals))
            cur = m.group(1).strip()
            vals = []
            continue
        if cur is None:
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            vals.append((k.strip(), v.strip()))
    if cur is not None:
        out.append((cur, vals))
    return out


def _to_tokens(value):
    toks = []
    for t in re.split(r"[\s,]+", value.strip()):
        if not t:
            continue
        if t in ("切走", "特判切走", "hp", "pp"):
            toks.append(t)
            continue
        if t.startswith("1000001"):
            toks.append(1000001)
            continue
        if re.match(r"^-?\d+$", t):
            toks.append(int(t))
            continue
        # 其它未知 token 忽略
    return toks


class PetScript(object):
    def __init__(self, name, tables):
        self.name = name
        self.tables = tables          # {table_name: {"default": [...], "vs": {...}}}

    def sequence(self, table, opp_species):
        tb = self.tables.get(table) or self.tables.get("循环") or {}
        seq = tb.get("vs", {}).get(int(opp_species or 0))
        if seq:
            return seq
        return tb.get("default") or []


class ScriptPackage(object):
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path.rstrip("\\/"))
        self.meta = {}
        self.bans = []
        self.first = []
        self.lineup = []
        self.switch_death = {}       # opp_species -> [our species]
        self.switch_active = {}
        self.pets = {}               # species -> PetScript
        self.species_by_name = {}
        self.warnings = []
        self._load()

    # ---------- 加载 ----------
    def _load(self):
        meta = os.path.join(self.path, "meta.ini")
        if os.path.isfile(meta):
            for sec, vals in _parse_ini(_read_text(meta)):
                for k, v in vals:
                    self.meta[k.lower()] = v
        self._load_bp()
        self._load_switch()
        self._load_pet_scripts()

    def _load_bp(self):
        p = os.path.join(self.path, "BP.ini")
        if not os.path.isfile(p):
            return
        self.bp_conds = []           # [{"key": (species,...), "first": [...], "lineup": [...]}]
        for sec, vals in _parse_ini(_read_text(p)):
            _d = {"first": [], "lineup": []}
            for k, v in vals:
                nums = [int(x) for x in re.split(r"[\s,]+", v) if x.isdigit()]
                if k == "禁用":
                    self.bans = nums
                elif k == "首发":
                    _d["first"] = nums
                elif k == "出战":
                    _d["lineup"] = nums
            if sec.upper() == "BP":
                self.first = _d["first"] or self.first
                self.lineup = _d["lineup"] or self.lineup
            else:
                try:
                    key = tuple(int(x) for x in sec.replace(",", "/").split("/") if x.strip())
                except ValueError:
                    continue
                if key and (_d["first"] or _d["lineup"]):
                    self.bp_conds.append({"key": key, "first": _d["first"],
                                          "lineup": _d["lineup"]})

    def _load_switch(self):
        p = os.path.join(self.path, "切换.ini")
        if not os.path.isfile(p):
            return
        sec_names = {}
        for sec, vals in _parse_ini(_read_text(p)):
            tgt = self.switch_death if sec == "死亡切换" else (
                self.switch_active if sec == "主动切换" else None)
            if tgt is None:
                continue
            for k, v in vals:
                try:
                    opp = int(k)
                except ValueError:
                    continue
                seq = [int(x) for x in re.split(r"[\s,]+", v) if x.isdigit()]
                if seq:
                    tgt[opp] = seq
            sec_names[sec] = len(vals)

    def _load_pet_scripts(self):
        d = os.path.join(self.path, "精灵出招")
        if not os.path.isdir(d):
            self.warnings.append("缺少 精灵出招/ 目录")
            return
        for fn in os.listdir(d):
            if not fn.lower().endswith(".ini"):
                continue
            name = os.path.splitext(fn)[0]
            try:
                text = _read_text(os.path.join(d, fn))
            except OSError:
                continue
            tables = {}
            for sec, vals in _parse_ini(text):
                tb = {"default": [], "vs": {}}
                for k, v in vals:
                    toks = _to_tokens(v)
                    if not toks:
                        continue
                    if k == "技能":
                        tb["default"] = toks
                    else:
                        try:
                            tb["vs"][int(k)] = toks
                        except ValueError:
                            continue
                tables[sec] = tb
            if tables.get("循环"):
                self.pets[name] = PetScript(name, tables)
            else:
                self.warnings.append("%s 缺少 [循环] 表，已跳过" % name)

    def match_condition(self, banned_species):
        """按对手禁我方 species 集合匹配条件段。"""
        if not self.bp_conds or not banned_species:
            return None
        banned = {int(x) for x in banned_species}
        best = None
        for cond in self.bp_conds:
            key = set(cond["key"])
            if key == banned:
                return cond
            if key and key.issubset(banned):
                if best is None or len(key) > len(best["key"]):
                    best = cond
        return best

    # ---------- 查询 ----------
    def attach_species(self, mapping):
        """映射 species -> 脚本。

        mapping 支持两种格式：
        - {species_id: 精灵名}（推荐，load_monster_names）
        - {精灵名: species_id}（旧格式）
        """
        n = 0
        if not mapping:
            return 0
        first_val = next(iter(mapping.values()))
        if isinstance(first_val, int):
            for name, sp in mapping.items():
                if name in self.pets:
                    self.species_by_name[int(sp)] = self.pets[name]
                    n += 1
        else:
            for sp, name in mapping.items():
                ps = self.pets.get(name)
                if ps is not None:
                    self.species_by_name[int(sp)] = ps
                    n += 1
        self.warnings.append("已绑定 %d 只 species" % n)
        return n

    def pet_of(self, species):
        return self.species_by_name.get(int(species or 0))

    def summary(self):
        return {
            "name": self.name,
            "pets": len(self.pets),
            "bound": len(self.species_by_name),
            "switch_death": len(self.switch_death),
            "switch_active": len(self.switch_active),
            "bans": len(self.bans),
            "first": len(self.first),
            "lineup": len(self.lineup),
            "warnings": self.warnings[:10],
        }


def load_species_names(monsters_ini):
    """从 Monsters2.ini 读取 名字→species id 映射。

    格式: [5000] / Name=圣灵谱尼 / Type=... / Skills=...
    """
    out = {}
    try:
        text = _read_text(monsters_ini)
    except OSError:
        return out
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip()
            continue
        if s.startswith("Name=") and cur and cur.isdigit():
            name = s[5:].strip()
            if name:
                out[name] = int(cur)
    return out


def load_monster_names(monsters_ini):
    """从 Monsters2.ini 读取 species id → 名称 映射（含重复名称的所有 id）。"""
    out = {}
    try:
        text = _read_text(monsters_ini)
    except OSError:
        return out
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip()
            continue
        if s.startswith("Name=") and cur and cur.isdigit():
            name = s[5:].strip()
            if name:
                out[int(cur)] = name
    return out


def load_package(path):
    return ScriptPackage(path)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python peak_scripts.py <方案目录>")
        sys.exit(1)
    pkg = ScriptPackage(sys.argv[1])
    print("方案:", pkg.name)
    print("meta:", pkg.meta)
    print("摘要:", pkg.summary())
    for name, ps in list(pkg.pets.items())[:3]:
        print("---", name)
        for tbl, tb in ps.tables.items():
            print("  [%s] default=%s vs=%d" % (tbl, tb["default"][:6], len(tb["vs"])))
