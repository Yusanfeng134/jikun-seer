"""BP 强度评分（方案 C）：种族值 + 脚本覆盖度 + 技能威力。"""

from __future__ import annotations

import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

CFG = r"E:\seer研究室\seer_cfg\json"
_SECTION = re.compile(r"^\[(\d+)\]\s*$")
_KV = re.compile(r"^([^=]+)=(.+)$")

STAT_KEYS = ("攻击", "防御", "特攻", "特防", "速度", "体力")


def _parse_monsters(path):
    """-> {pid: {"stats": int, "skills": [sid...], "type": int}}"""
    out = {}
    cur = None
    rec = None
    with open(path, encoding="gbk", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if not line:
                continue
            m = _SECTION.match(line)
            if m:
                if cur is not None and rec:
                    out[cur] = rec
                cur = int(m.group(1))
                rec = {"stats": 0, "skills": [], "type": 0}
                continue
            if cur is None or rec is None:
                continue
            m2 = _KV.match(line)
            if not m2:
                continue
            k, v = m2.group(1).strip(), m2.group(2).strip()
            if k in STAT_KEYS:
                try:
                    rec["stats"] += int(v)
                except ValueError:
                    pass
            elif k in ("Skills", "skills"):
                rec["skills"] = [int(x) for x in re.split(r"[,;\s]+", v) if x.isdigit()]
            elif k == "Type":
                try:
                    rec["type"] = int(v)
                except ValueError:
                    pass
    if cur is not None and rec:
        out[cur] = rec
    return out


def _parse_move_power(path):
    """-> {skillId: power}"""
    out = {}
    cur = None
    power = 0
    with open(path, encoding="gbk", errors="replace") as fh:
        for line in fh:
            m = _SECTION.match(line.rstrip("\r\n"))
            if m:
                if cur is not None:
                    out[cur] = power
                cur = int(m.group(1))
                power = 0
                continue
            if cur is not None and line.startswith("power="):
                try:
                    power = int(line.split("=", 1)[1])
                except ValueError:
                    power = 0
    if cur is not None:
        out[cur] = power
    return out


class BPStrength:
    def __init__(self, policy=None, log=print):
        self.log = log
        self.monsters = {}
        self.move_power = {}
        try:
            self.monsters = _parse_monsters(os.path.join(CFG, "Monsters2.ini"))
            self.move_power = _parse_move_power(os.path.join(CFG, "moves.ini"))
        except Exception as e:                       # noqa: BLE001
            log("强度表加载失败: %s" % e)
        self.coverage = self._coverage(policy)
        self._stats_max = max((m["stats"] for m in self.monsters.values()), default=1) or 1
        self._power_max = max(self.move_power.values(), default=1) or 1
        self._cov_max = max(self.coverage.values(), default=1) or 1

    def _coverage(self, policy):
        """脚本覆盖度：每只精灵在方案里出现多少次（对位规则行数）。"""
        cov = {}
        try:
            from names import get_names
            nm = get_names()
            # 名字 -> 精灵ID（反向）
            name2pid = {}
            for pid, name in nm.pets.items():
                name2pid.setdefault(name, pid)
            for pet_name, plan in (getattr(policy, "plans", {}) or {}).items():
                pid = name2pid.get(pet_name)
                if not pid:
                    continue
                total = 0
                for table in (plan or {}).values():
                    if isinstance(table, dict):
                        total += len(table.get("vs") or {})
                        if table.get("default"):
                            total += 1
                cov[pid] = cov.get(pid, 0) + total
        except Exception:                            # noqa: BLE001
            pass
        return cov

    # ---------------------------------------------------------------- 评分
    def score(self, pid):
        m = self.monsters.get(pid) or {}
        stats = m.get("stats", 0)
        max_power = max((self.move_power.get(s, 0) for s in (m.get("skills") or [])),
                        default=0)
        cov = self.coverage.get(pid, 0)
        s = (0.40 * stats / self._stats_max
             + 0.25 * max_power / self._power_max
             + 0.35 * cov / self._cov_max)
        return s

    def rank(self, pids):
        """按强度降序返回 [(pid, score)]。"""
        return sorted(((p, self.score(p)) for p in pids), key=lambda x: -x[1])

    def ban_targets(self, opp_pids, n=3):
        return [p for p, _s in self.rank([p for p in opp_pids if p])][:n]

    def first_pick(self, my_pids):
        ranked = self.rank([p for p in my_pids if p])
        return ranked[0][0] if ranked else None
