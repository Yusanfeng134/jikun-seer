"""Read-only evidence from decoded settlements, scoped to a single battle."""
import os

# Official battle_effects.ini classification (verified against PetFightMsgManager.cs:210-226):
# statusList[i] != 0 means battle_effects.ini entry [i] is active (value = remaining rounds).
# Type=0: hard control (cannot act):
#   0麻痹 6害怕 7疲惫 8睡眠 9石化 15冰封 19瘫痪 22焚烬 23诅咒 27感染 39神游 40空定 41狂信
HARD_CONTROL_IDS = frozenset({0, 6, 7, 8, 9, 15, 19, 22, 23, 27, 39, 40, 41})
# Statuses that forbid active pet switching (19瘫痪, 32凝滞):
NO_SWITCH_IDS = frozenset({19, 32})
# Official SignBuff.ini classification (delivered via 2505 FightSignInfo signInfo[]):
# Shield SignBuffs (absorb attack damage): 2精灵护盾, 10地葬秘法, 45拥君之盾, 72暗影护盾, 116狩杀之的
SIGN_SHIELD_IDS = frozenset({2, 10, 45, 72, 116})
# Barrier SignBuffs (absorb fixed/percent damage): 3精灵护罩, 10地葬秘法, 46绝缘之罩, 116狩杀之的
SIGN_BARRIER_IDS = frozenset({3, 10, 46, 116})
# Damage-immunity/block SignBuffs: 38圣辉之羽, 48红色龙鳞, 51白色龙鳞, 120武道, 170鬼祰·魅, 204胜之道
SIGN_IMMUNE_IDS = frozenset({38, 48, 51, 120, 170, 204})
# Switch-forbidding SignBuffs: 173四杀鬼囹
SIGN_NO_SWITCH_IDS = frozenset({173})
# Skill-blocking SignBuffs: 28技能解析, 101蚩庸之锁, 182/183/184骑士决斗
SIGN_SKILL_BLOCK_IDS = frozenset({28, 101, 182, 183, 184})
_LOADED_HARD_IDS = None
_LOADED_SIGN_TABLES = None


def _load_hard_control_ids():
    """Load Type=0 hard-control effect IDs from battle_effects.ini with built-in fallback."""
    global _LOADED_HARD_IDS
    if _LOADED_HARD_IDS is not None:
        return _LOADED_HARD_IDS
    ids = set(HARD_CONTROL_IDS)
    candidates = []
    try:
        import client_paths as _CP
        if getattr(_CP, "SEER_JSON", ""):
            candidates.append(os.path.join(str(_CP.SEER_JSON), "battle_effects.ini"))
    except Exception:  # noqa: BLE001
        pass
    candidates.append(r"E:\seer研究室\seer_cfg\json\battle_effects.ini")
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            try:
                txt = raw.decode("gbk")
            except UnicodeDecodeError:
                txt = raw.decode("utf-8", "replace")
            cur = None
            for line in txt.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("[") and line.endswith("]"):
                    try:
                        cur = int(line[1:-1].strip())
                    except ValueError:
                        cur = None
                elif cur is not None and line.startswith("Type="):
                    try:
                        if int(line.split("=", 1)[1].strip()) == 0:
                            ids.add(cur)
                        else:
                            ids.discard(cur)
                    except ValueError:
                        pass
            break
        except OSError:
            continue
    _LOADED_HARD_IDS = frozenset(ids)
    return _LOADED_HARD_IDS


def _load_sign_tables():
    """Load SignBuff.ini categories with built-in fallbacks."""
    global _LOADED_SIGN_TABLES
    if _LOADED_SIGN_TABLES is not None:
        return _LOADED_SIGN_TABLES
    shield_ids = set(SIGN_SHIELD_IDS)
    immune_ids = set(SIGN_IMMUNE_IDS)
    no_switch_ids = set(SIGN_NO_SWITCH_IDS)
    skill_block_ids = set(SIGN_SKILL_BLOCK_IDS)
    candidates = []
    try:
        import client_paths as _CP
        if getattr(_CP, "SEER_JSON", ""):
            candidates.append(os.path.join(str(_CP.SEER_JSON), "SignBuff.ini"))
    except Exception:  # noqa: BLE001
        pass
    candidates.append(r"E:\seer研究室\seer_cfg\json\SignBuff.ini")
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            try:
                txt = raw.decode("gbk")
            except UnicodeDecodeError:
                txt = raw.decode("utf-8", "replace")
            cur = None
            buf = {}

            def _flush(cid, kv):
                if cid is None:
                    return
                desc = "%s %s %s" % (kv.get("dec", ""), kv.get("Des", ""), kv.get("spDes", ""))
                if any(w in desc for w in ("护盾", "护罩")):
                    shield_ids.add(cid)
                if any(w in desc for w in ("无法主动切换", "无法切换精灵", "不能切换")):
                    no_switch_ids.add(cid)
                if any(w in desc for w in ("属性技能无效", "攻击技能无效", "无法行动", "技能无法使用")):
                    skill_block_ids.add(cid)
                if any(w in desc for w in ("抵挡对手的攻击", "免疫受到的攻击伤害")):
                    immune_ids.add(cid)

            for line in txt.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("[") and line.endswith("]"):
                    _flush(cur, buf)
                    try:
                        cur = int(line[1:-1].strip())
                    except ValueError:
                        cur = None
                    buf = {}
                elif "=" in line and cur is not None:
                    k, v = line.split("=", 1)
                    buf[k.strip()] = v.strip()
            _flush(cur, buf)
            break
        except OSError:
            continue
    _LOADED_SIGN_TABLES = (
        frozenset(shield_ids),
        frozenset(immune_ids),
        frozenset(no_switch_ids),
        frozenset(skill_block_ids),
    )
    return _LOADED_SIGN_TABLES


def classify_sign_info(rows):
    """Classify active 2505 signInfo (FightSignInfo) entries against SignBuff.ini.

    Returns dict(shield_value, has_shield, has_immune, switch_locked, skill_blocked, active_ids).
    """
    shield_ids, immune_ids, no_switch_ids, skill_block_ids = _load_sign_tables()
    shield_value = 0
    has_shield = False
    has_barrier = False
    has_immune = False
    switch_locked = False
    skill_blocked = False
    active_ids = set()
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        for item in row.get("signInfo") or ():
            if not isinstance(item, dict):
                continue
            sid = _number(item.get("id"))
            if sid is None or sid <= 0:
                continue
            lv = _number(item.get("lvNum")) or 0
            rd = _number(item.get("roundNum")) or 0
            sp = _number(item.get("spValue")) or 0
            if lv <= 0 and rd <= 0 and sp <= 0:
                continue
            active_ids.add(sid)
            if sid in shield_ids or sid in SIGN_BARRIER_IDS:
                has_shield = True
                if sp > 0:
                    shield_value += sp
            if sid in SIGN_BARRIER_IDS:
                has_barrier = True
            if sid in immune_ids:
                has_immune = True
            if sid in no_switch_ids:
                switch_locked = True
            if sid in skill_block_ids:
                skill_blocked = True
    return {
        "shield_value": shield_value,
        "has_shield": has_shield,
        "has_barrier": has_barrier,
        "has_immune": has_immune,
        "switch_locked": switch_locked,
        "skill_blocked": skill_blocked,
        "active_ids": sorted(active_ids),
    }


def classify_status(rows):
    """Classify active battle_effects in 2505 statusList, type==0 sideEffects, and signInfo.

    Returns dict(hard_control, switch_locked, hard_ids, no_switch_ids, any_nonzero, sign).
    Type=1 debuffs (e.g. 中毒/烧伤/冻伤) and Type=2 buffs (e.g. 免疫/异常免疫/星赐/超频)
    do NOT set hard_control=True.
    """
    hard_table = _load_hard_control_ids()
    hard_ids = set()
    no_switch_ids = set()
    any_nonzero = False
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        slist = row.get("statusList") or ()
        for idx, val in enumerate(slist):
            if val:
                any_nonzero = True
                if idx in hard_table:
                    hard_ids.add(idx)
                if idx in NO_SWITCH_IDS:
                    no_switch_ids.add(idx)
        for eff in row.get("sideEffects") or ():
            if not isinstance(eff, dict):
                continue
            if _number(eff.get("type")) == 0 and _number(eff.get("parm")):
                eid = _number(eff.get("id"))
                if eid is not None:
                    any_nonzero = True
                    if eid in hard_table:
                        hard_ids.add(eid)
                    if eid in NO_SWITCH_IDS:
                        no_switch_ids.add(eid)
    sign = classify_sign_info(rows)
    return {
        "hard_control": bool(hard_ids),
        "switch_locked": bool(no_switch_ids) or bool(sign["switch_locked"]),
        "hard_ids": sorted(hard_ids),
        "no_switch_ids": sorted(no_switch_ids),
        "any_nonzero": any_nonzero,
        "sign": sign,
    }


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


class ServerActions:
    def __init__(self):
        self.remaining = {}
        self.active = 0
        self.forced = False
        self.status = self.locks = self.effects = 0
        self.hard_control = False
        self.switch_locked = False
        self.hard_control_ids = []
        self.switch_locked_ids = []
        self.stats = dict(snapshots=0, zero_pp=0, all_zero=0, prevented=0,
                          status_turns=0, switch_rejected=0)

    def observe(self, rows, segments):
        if not rows:
            return
        self.active = rows[-1].get("petcatchtime") or 0
        self.forced = any(r.get("requireSwitchCatchTime") for r in rows)
        self.status = sum(bool(s) for s in rows[-1].get("statusList") or [])
        self.locks = sum(bool(s) for s in rows[-1].get("lockedSkillArr") or [])
        self.effects = sum(len(s.get("sideEffects") or []) for s in segments
                           if isinstance(s.get("sideEffects"), (tuple, list)))
        st_info = classify_status(rows)
        self.hard_control = st_info["hard_control"]
        self.switch_locked = st_info["switch_locked"]
        self.hard_control_ids = st_info["hard_ids"]
        self.switch_locked_ids = st_info["no_switch_ids"]
        self.stats["status_turns"] += int(bool(self.status))
        for row in rows:
            actor = row.get("petcatchtime")
            if not actor:
                continue
            pp = {}
            for rec in row.get("skillList") or []:
                if not isinstance(rec, dict):
                    continue
                sid, left = _number(rec.get("skillId")), _number(rec.get("pp"))
                if sid and sid > 0 and left is not None and left >= 0:
                    pp[sid] = min(pp.get(sid, left), left)
            if not pp:
                continue
            # An omitted skill or an empty list is not proof of zero PP.
            # Update only entries actually reported for this actor.
            self.remaining.setdefault(actor, {}).update(pp)
            self.stats["snapshots"] += 1
            self.stats["zero_pp"] += sum(v == 0 for v in pp.values())
            self.stats["all_zero"] += int(len(pp) >= 5 and not any(pp.values()))

    def observe_switch(self, actor, skill_list):
        """AI Phase D: ingest authoritative skillList from S2C 2407 switch-in."""
        actor = _number(actor)
        if not actor or not skill_list:
            return
        pp = {}
        for rec in skill_list:
            if not isinstance(rec, dict):
                continue
            sid, left = _number(rec.get("skillId")), _number(rec.get("pp"))
            if sid and sid > 0 and left is not None and left >= 0:
                pp[sid] = min(pp.get(sid, left), left)
        if not pp:
            return
        self.remaining.setdefault(actor, {}).update(pp)
        self.stats["snapshots"] += 1
        self.stats["zero_pp"] += sum(v == 0 for v in pp.values())
        self.stats["all_zero"] += int(len(pp) >= 5 and not any(pp.values()))

    def allowed(self, actor, sid):
        snapshot = self.remaining.get(actor, {})
        if sid in snapshot:
            return snapshot[sid] > 0
        return len(snapshot) < 5

    def exhausted(self, actor, skills):
        snapshot = self.remaining.get(actor)
        if not snapshot:
            return False
        if len(snapshot) >= 5 and not any(snapshot.values()):
            return True
        return bool(skills) and not any(self.allowed(actor, sid) for sid in skills if sid)

    def rank(self, actor, ranked, used):
        """Project remaining PP into the policy's cumulative PP accounting."""
        pp = self.remaining.get(actor)
        if not pp:
            return ranked
        result = []
        for sid, limit, score in ranked or []:
            if not self.allowed(actor, sid):
                continue
            if sid in pp:
                limit = used.get((actor, sid), 0) + pp[sid]
            result.append((sid, limit, score))
        return result

    def evidence(self):
        # Nonzero status or lock fields also occurred on successful turns.
        # They are diagnostics, never a substitute for explicit PP.
        return dict(status_count=self.status, lock_count=self.locks, effect_count=self.effects,
                    require_switch=bool(self.forced))
