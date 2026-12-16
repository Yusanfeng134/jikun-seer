"""Offline-testable HP state and zero-action accounting. No packet I/O."""
from __future__ import annotations

try:
    from action_state import classify_status as _classify_status
except Exception:  # noqa: BLE001
    _classify_status = None


def _number(value):
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return None


def _limit(settings, name):
    value = _number(settings.get(name))
    # Retain the original default on invalid input. Never allow a one-frame exit.
    return value if value is not None and 2 <= value <= 4 else 2


class CombatHealth:
    def __init__(self, settings):
        self.limits = {
            "unknown": _limit(settings, "FLASH_HP_UNKNOWN_LIMIT"),
            "alive": _limit(settings, "FLASH_ZERO_ACTION_LIMIT"),
        }
        self.unknown = set()
        self.seen = set()
        self.stats = dict(limits=self.limits, unknown=0, degraded=0, zero=0, ignored=0,
                          non_damage=0, state_changed=0, status_skipped=0)
        self.last_hp = {}
        self.reset()

    def reset(self):
        self.actor = None
        self.streak = 0
        self.failed_skill = 0

    def degraded(self, actor):
        return actor in self.unknown

    def observe(self, rows, sent_actor, sent_skill, round_num, sent_non_damage=False,
                sent_controlled=False):
        """Inspect all own segments together. Only a consumed action can count once.

        v1.9.9: non-damage/status skills and any own HP change are not zero-action.
        v1.9.24: locked skills / extra control evidence (sent_controlled) are
        not "skill failed" either.
        """
        if not rows:
            return None
        actor = rows[-1].get("petcatchtime")
        if not actor:
            return None
        if self.actor != actor:
            self.reset()
            self.actor = actor
        current = [row for row in rows if row.get("petcatchtime") == actor]
        snapshots = {}
        for row in rows:
            for change in row.get("changehps") or []:
                if not isinstance(change, dict):
                    continue
                key, value = _number(change.get("id")), _number(change.get("hp"))
                if key and value is not None and value >= 0:
                    snapshots[key] = value
                    self.unknown.discard(key)
        hp = _number(current[-1].get("remainHp"))
        maximum = _number(current[-1].get("maxHp"))
        known = snapshots.get(actor)
        forced = any(r.get("requireSwitchCatchTime") for r in current)
        dead = known == 0 or (hp == 0 and (maximum or 0) > 0)
        # v1.9.9: track own HP across observations. A change means the action/round
        # had an observable effect even if 2505 omits skillID (attribute/control/heal,
        # or an opponent effect); such a round must not count as zero-action.
        cur_hp = {}
        for row in rows:
            _ct = row.get("petcatchtime")
            _h = _number(row.get("remainHp"))
            if _ct and _h is not None and _h > 0:
                cur_hp[_ct] = _h
            for change in row.get("changehps") or []:
                if not isinstance(change, dict):
                    continue
                _k, _v = _number(change.get("id")), _number(change.get("hp"))
                if _k and _v is not None and _v > 0:
                    cur_hp[_k] = _v
        hp_changed = any(k in self.last_hp and self.last_hp[k] != v
                         for k, v in cur_hp.items())
        if cur_hp:
            self.last_hp.update(cur_hp)
        if dead or forced:
            self.unknown.discard(actor)
            self.reset()
            return None
        # v1.9.15/v1.9.25: 仅 battle_effects.ini Type=0 硬控（麻痹/害怕/疲惫/睡眠/石化/
        # 冰封/瘫痪/焚烬/诅咒/感染/神游/空定/狂信）才导致无法行动；Type=1 弱化(中毒/烧伤)
        # 与 Type=2 增益(免疫/异常免疫/星赐/超频)不应按受控跳过。
        try:
            if _classify_status is not None:
                _status_active = bool(_classify_status(rows).get("hard_control"))
            else:
                _status_active = any(bool(x) for row in rows
                                     for x in (row.get("statusList") or []))
        except Exception:                  # noqa: BLE001
            _status_active = False
        if _status_active:
            self.stats["status_skipped"] += 1
            self.reset()
            return None
        if sent_controlled:
            self.stats["status_skipped"] += 1
            self.reset()
            return None
        if sent_non_damage:
            self.stats["non_damage"] += 1
            self.reset()
            return None
        if hp_changed:
            self.stats["state_changed"] += 1
            self.reset()
            return None
        missing = (hp or 0) <= 0 and known is None
        state = "unknown" if missing else "alive"
        if missing:
            self.unknown.add(actor)
            self.stats["unknown"] += 1
        else:
            self.unknown.discard(actor)
        if any(r.get("skillID") for r in rows):
            self.reset()
            return None
        if sent_actor and sent_actor != actor:
            self.reset()
            return None
        if not sent_skill or len(current) != len(rows):
            self.stats["ignored"] += 1
            return None
        key = (actor, round_num)
        if round_num and key in self.seen:
            self.stats["ignored"] += 1
            return None
        if round_num:
            self.seen.add(key)
        self.streak += 1
        self.stats["zero"] += 1
        self.failed_skill = sent_skill
        return dict(state=state, streak=self.streak, threshold=self.limits[state],
                    snapshot=known is not None)

    def conservative(self, actor, ranked, moves, used, bad, pet_bad, allowed):
        """Prefer a reliable, usable alternative without inferring damage or HP."""
        options = []
        for index, (sid, limit, _score) in enumerate(ranked or ()):
            if not sid or sid not in allowed or sid in bad or (actor, sid) in pet_bad:
                continue
            remaining = (_number(limit) or 0) - used.get((actor, sid), 0)
            if remaining <= 0:
                continue
            move = moves.get(sid) or {}
            accuracy = _number(move.get("accuracy")) or 0
            power = _number(move.get("power")) or 0
            options.append(((sid != self.failed_skill, power > 0 and accuracy >= 90,
                             accuracy, remaining, -index), sid))
        if not options:
            return 0
        return max(options)[1]
