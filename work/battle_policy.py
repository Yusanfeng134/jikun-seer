# -*- coding: utf-8 -*-
"""出战策略：基于本地技能/属性数据库选择最优技能与最强阵容。

数据源（雷小伊/官方客户端同款配置）：
  C:\\Users\\陈富楚\\Desktop\\赛尔号\\seer_cfg\\json\\
    moves.ini          [技能ID] name/pp/power/Category/Type/Accuracy...
    skillTypes.ini     [属性ID] Name=属性名
    typesRelation.ini  [攻击属性] 防御属性=倍率
    Monsters2.ini      [精灵ID] Name/Type

接口：
  policy = BattlePolicy()
  policy.team_score(pet)                  # 精灵强度评分（用于 BP 选人）
  policy.best_skill(pet, opp_attr=None)   # 选技能
  policy.best_switch(pets, opp_attr=None) # 选换宠目标
"""
import os

import client_paths as CP
import re
import battle_knowledge as BK

DB_DIR = CP.SEER_JSON


def _read_gbk(path):
    try:
        with open(path, "rb") as stream:
            return stream.read().decode("gbk", "replace")
    except OSError:
        return ""


def _parse_ini_sections(text):
    """通用 [ID] / k=v 解析，返回 {section: {k: v}}。"""
    out = {}
    cur = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        m = re.match(r"\[([^\]]+)\]", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, {})
            continue
        if cur is not None and "=" in line:
            k, v = line.split("=", 1)
            out[cur][k.strip()] = v.strip()
    return out


def _parse_type_relation(text):
    """[攻击属性] 防御属性=倍率 -> {攻击: {防御: 倍率}}"""
    out = {}
    cur = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        m = re.match(r"\[([^\]]+)\]", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, {})
            continue
        if cur and "=" in line:
            k, v = line.split("=", 1)
            try:
                out[cur][k.strip()] = float(v.strip())
            except ValueError:
                pass
    return out


class BattlePolicy:
    def __init__(self, db_dir=DB_DIR):
        self.db_dir = db_dir
        self.moves = {}       # skill_id(int) -> dict(name,pp,power,category,type,accuracy,priority)
        self.type_names = {}  # type_id(int) -> 属性名
        self.type_chart = {}  # 攻击属性名 -> {防御属性名: 倍率}
        self.monsters = {}    # species_id(int) -> {'name':..., 'type': 属性名}
        self.kb = None        # 魂印/技能效果知识库
        self._likely_moves = {}
        self._soul_mods = {}
        self.matchup = {}          # 对手 species -> [场次, 胜场]
        self.matchup_threats = set()  # 历史胜率低的对手物种
        self.loaded = False

    # ---------- 加载 ----------
    def load(self):
        if self.loaded:
            return self
        # 属性 id -> 名字
        for sid, kv in _parse_ini_sections(_read_gbk(os.path.join(self.db_dir, "skillTypes.ini"))).items():
            name = kv.get("Name") or ""
            try:
                self.type_names[int(sid)] = name
            except ValueError:
                pass
        # 克制表
        self.type_chart = _parse_type_relation(
            _read_gbk(os.path.join(self.db_dir, "typesRelation.ini")))
        # 技能表
        for sid, kv in _parse_ini_sections(_read_gbk(os.path.join(self.db_dir, "moves.ini"))).items():
            try:
                key = int(sid)
            except ValueError:
                continue
            try:
                power = int(float(kv.get("power") or 0))
            except ValueError:
                power = 0
            try:
                category = int(kv.get("Category") or 0)
            except ValueError:
                category = 0
            try:
                mtype = int(kv.get("Type") or 0)
            except ValueError:
                mtype = 0
            try:
                acc = float(kv.get("Accuracy") or 100)
            except ValueError:
                acc = 100.0
            try:
                pri = int(kv.get("Priority") or 0)
            except ValueError:
                pri = 0
            try:
                musthit = 1 if int(kv.get("MustHit") or 0) else 0
            except ValueError:
                musthit = 0
            try:
                atknum = int(kv.get("AtkNum") or 0)
            except ValueError:
                atknum = 0
            try:
                crit = int(float(kv.get("CritRate") or 0))
            except ValueError:
                crit = 0
            self.moves[key] = {
                "name": kv.get("name") or "",
                "pp": _safe_int(kv.get("pp"), 0),
                "power": power,
                "category": category,
                "type": mtype,
                "type_name": self.type_names.get(mtype, ""),
                "accuracy": acc,
                "priority": pri,
                "musthit": musthit,
                "atknum": atknum,
                "crit": crit,
            }
        # 精灵表（只需 Type / Name）
        for mid, kv in _parse_ini_sections(_read_gbk(os.path.join(self.db_dir, "Monsters2.ini"))).items():
            try:
                key = int(mid)
            except ValueError:
                continue
            tname = ""
            try:
                tname = self.type_names.get(int(kv.get("Type") or 0), "")
            except ValueError:
                pass
            self.monsters[key] = {
                "name": kv.get("Name") or "",
                "type": tname,
                "hp": _safe_int(kv.get("体力"), 0),
                "atk": _safe_int(kv.get("物攻"), 0),
                "def": _safe_int(kv.get("物防"), 0),
                "spa": _safe_int(kv.get("特攻"), 0),
                "spd": _safe_int(kv.get("特防"), 0),
                "spe": _safe_int(kv.get("速度"), 0),
                "skills": kv.get("Skills") or "",
                "real_id": _safe_int(kv.get("RealId"), 0),
            }
        try:
            self.kb = BK.get_knowledge()
        except Exception:                      # noqa: BLE001
            self.kb = None
        self.loaded = True
        return self

    # ---------- v1.6.0 统一技能库（skill_effects） ----------
    _SKILL_W = {
        "施加异常": 10.0, "附加伤害": 5.0, "增伤": 6.0, "恢复": 6.0,
        "先制": 8.0, "强化": 5.0, "消除回合": 5.0, "吸血": 5.0,
        "效果无效": 8.0, "消除强化": 5.0, "弱化": 4.0, "致命一击": 5.0,
        "减PP": 3.0, "吸强": 5.0, "减伤": 5.0, "免伤": 6.0,
        "护盾": 5.0, "免疫异常": 6.0, "闪避": 5.0, "解除弱化": 3.0,
        "免疫": 6.0, "控制": 9.0,
    }

    def _ensure_skills(self):
        """把 skill_effects 的完整技能数据合并进 self.moves（保留 ini 里的 pp/crit）。"""
        if getattr(self, "_skills_unified", False):
            return
        self._skills_unified = True
        try:
            import skill_effects as _SK
            _SK._ensure()
            recs = getattr(_SK, "_COMPILED", None) or {}
        except Exception:                  # noqa: BLE001
            recs = {}
        n = 0
        for _sid_s, rec in (recs or {}).items():
            if not isinstance(rec, dict):
                continue
            try:
                sid = int(_sid_s)
            except (TypeError, ValueError):
                continue
            base = self.moves.get(sid) or {}

            def _i(v, d=0):
                try:
                    return int(float(v))
                except (TypeError, ValueError):
                    return d

            cat = _i(rec.get("category"), _i(base.get("category")))
            typ = _i(rec.get("type"), _i(base.get("type")))
            pri = _i(rec.get("priority"))
            if pri > 2147483647:
                pri -= 4294967296
            elif pri > 32767:
                pri -= 65536
            self.moves[sid] = {
                "name": rec.get("name") or base.get("name") or "",
                "pp": _i(base.get("pp")),
                "power": _i(rec.get("power")),
                "category": cat,
                "type": typ,
                "type_name": (rec.get("type_name") or base.get("type_name")
                              or self.type_names.get(typ, "")),
                "accuracy": float(rec.get("accuracy") or 100),
                "priority": pri,
                "musthit": 1 if rec.get("musthit") else 0,
                "atknum": _i(rec.get("atk_num")),
                "crit": _i(base.get("crit")),
                "tags": list(rec.get("tags") or []),
                "effects": rec.get("effects") or [],
                "effect_ids": rec.get("effect_ids") or [],
            }
            n += 1
        self._unified_skill_n = n

    def skill_tags(self, skill_id):
        """技能效果标签（统一来源：skill_effects）。"""
        try:
            sid = int(skill_id or 0)
        except (TypeError, ValueError):
            return set()
        self._ensure_skills()
        rec = self.moves.get(sid) or {}
        tags = rec.get("tags")
        if tags:
            return set(tags)
        try:
            if self.kb is not None:
                return set(self.kb.skill_tags(sid) or {})
        except Exception:                  # noqa: BLE001
            pass
        return set()

    def skill_bonus(self, skill_id, ctx=None):
        """技能附加价值分（统一来源），公式与旧 battle_knowledge.skill_bonus 对齐。"""
        try:
            sid = int(skill_id or 0)
        except (TypeError, ValueError):
            return 0.0
        self._ensure_skills()
        rec = self.moves.get(sid) or {}
        tags = rec.get("tags")
        if not tags:
            try:
                if self.kb is not None:
                    return float(self.kb.skill_bonus(sid, ctx))
            except Exception:              # noqa: BLE001
                pass
            return 0.0
        from collections import Counter
        cnt = Counter()
        for e in (rec.get("effects") or []):
            for t in (e.get("tags") or []):
                if t:
                    cnt[t] += 1
        if not cnt:
            for t in tags:
                cnt[t] += 1
        ctx = ctx or {}
        my_low = float(ctx.get("my_hp_ratio") or 1.0) < 0.35
        opp_low = float(ctx.get("opp_hp_ratio") or 1.0) < 0.30
        opp_soul = float(ctx.get("opp_soul") or 0.0) >= 6.0
        total = 0.0
        for tag, c in cnt.items():
            w = self._SKILL_W.get(tag, 2.0) * min(int(c), 3)
            if my_low and tag in ("恢复", "吸血", "减伤", "免伤",
                                  "护盾", "免疫异常"):
                w *= 2.0
            if opp_low and tag in ("附加伤害", "增伤", "先制", "致命一击"):
                w *= 1.4
            if opp_soul and tag in ("施加异常", "效果无效"):
                w *= 1.4
            total += w
        return min(45.0, total)

    def load_matchup(self, paths):
        """从 match_stats.jsonl 学习对手物种胜率，返回威胁物种集合。"""
        import json as _json
        n = {}
        for path in paths or []:
            try:
                with open(path, encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            d = _json.loads(line)
                        except Exception:          # noqa: BLE001
                            continue
                        osp = d.get("opp_species") or []
                        if not osp:
                            continue
                        won = 1 if d.get("won") else 0
                        for sp in set(osp):
                            it = n.setdefault(int(sp), [0, 0])
                            it[0] += 1
                            it[1] += won
            except OSError:
                continue
        self.matchup = {k: v for k, v in n.items() if v[0] > 0}
        self.matchup_threats = {k for k, v in n.items()
                                if v[0] >= 3 and (v[1] / float(v[0])) < 0.40}
        return self.matchup_threats

    # ---------- 查询 ----------
    def resolve_species_id(self, species_id):
        """将无属性/皮肤 ID 回溯到本体物种 ID（保留自带完整属性的独立变体）。"""
        if not self.loaded:
            self.load()
        try:
            sid = int(species_id or 0)
        except (TypeError, ValueError):
            return 0
        if sid <= 0:
            return 0
        rec = self.monsters.get(sid)
        if rec and rec.get("type"):
            return sid
        if rec and int(rec.get("real_id") or 0) > 0:
            return int(rec["real_id"])
        if self.kb is not None:
            try:
                base = int(self.kb.resolve_species_id(sid) or 0)
                if base > 0 and base != sid:
                    return base
            except Exception:                      # noqa: BLE001
                pass
        return sid

    def _mon(self, species_id):
        sid = self.resolve_species_id(species_id)
        return self.monsters.get(sid) or self.monsters.get(int(species_id or 0)) or {}

    def effective_soul_score(self, species_id):
        """综合魂印/画像强度分：官方魂印（petEffectIcons+effectIcon+皮肤回溯）> 名称索引 > 技能池推断。"""
        if not self.loaded:
            self.load()
        try:
            sid = int(species_id or 0)
        except (TypeError, ValueError):
            return 0.0
        if sid <= 0 or self.kb is None:
            return 0.0
        sc = float(self.kb.soul_score_by_species(sid) or 0.0)
        if sc > 0:
            return sc
        mon = self._mon(sid)
        nm = mon.get("name") or ""
        if nm:
            sc = float(self.kb.soul_score(nm) or 0.0)
            if sc > 0:
                return sc
        # 兜底：对无魂印条目的现代/特殊精灵按其技能池自动推断画像分（保守上限 10.0）
        try:
            lm = self.likely_moves(sid)
            sids = [int(m.get("id") or 0) for m in (lm.get("moves") or []) if m.get("id")]
            if sids:
                return float(self.kb.infer_score_from_skills(sids) or 0.0)
        except Exception:                          # noqa: BLE001
            pass
        return 0.0

    def attr_of(self, species_id):
        m = self._mon(species_id)
        return (m or {}).get("type") or ""

    def factor(self, atk_type_name, def_type_name):
        """属性克制倍率；支持双属性（"光 战斗"），按单属性倍率连乘。"""
        if not atk_type_name or not def_type_name:
            return 1.0
        atk_parts = [x for x in str(atk_type_name).replace("、", " ").split() if x]
        def_parts = [x for x in str(def_type_name).replace("、", " ").split() if x]
        if not atk_parts or not def_parts:
            return 1.0
        f = 1.0
        for a in atk_parts:
            row = self.type_chart.get(a) or {}
            for d in def_parts:
                f *= row.get(d, 1.0)
        return f

    def move_power(self, skill_id):
        return (self.moves.get(int(skill_id or 0)) or {}).get("power", 0)

    # ---------- 评分 ----------
    def pet_score(self, pet):
        """精灵强度：最好技能威力 + 技能强化等级 + 等级。"""
        if not self.loaded:
            self.load()
        skills = _pet_skill_ids(pet)
        powers = sorted((self.move_power(s) for s in skills), reverse=True)
        best = powers[0] if powers else 0
        second = powers[1] if len(powers) > 1 else 0
        try:
            sl = max((pet.get("skill_levels") or [0]) or [0])
        except Exception:
            sl = 0
        try:
            lvl = int(pet.get("level") or 0)
        except Exception:
            lvl = 0
        _soul = 0.0
        _stat = 0.0
        try:
            _mid = int(pet.get("id") or 0)
            _mon = self._mon(_mid)
            if self.kb is not None:
                _soul = self.effective_soul_score(_mid)
            # 种族值：伤害项看技能类别（1物理/2特殊），耐久+速度加权
            _cat = 0
            _best_sid = self.best_skill(pet)
            _cat = int((self.moves.get(int(_best_sid)) or {}).get("category") or 0)
            _off = _mon.get("atk") if _cat == 1 else _mon.get("spa")
            if not _off:
                _off = max(_mon.get("atk") or 0, _mon.get("spa") or 0)
            _stat = ((_mon.get("hp") or 0) * 0.35 + (_off or 0) * 0.55
                     + ((_mon.get("def") or 0) + (_mon.get("spd") or 0)) * 0.18
                     + (_mon.get("spe") or 0) * 0.30)
        except Exception:                          # noqa: BLE001
            _soul = 0.0
        try:
            _ms = self.moveset_score(pet) * 0.45
        except Exception:                          # noqa: BLE001
            _ms = 0.0
        return (best * 1.0 + second * 0.3 + sl * 3.0 + lvl * 0.5
                + _soul * 18.0 + _stat + _ms)

    def best_skill(self, pet, opp_species=0):
        """选技能：威力 × 属性克制 × 命中，优先伤害技能；无伤害技能时取命中最高。"""
        if not self.loaded:
            self.load()
        skills = _pet_skill_ids(pet)
        if not skills:
            return 0
        opp_attr = self.attr_of(opp_species) if opp_species else ""
        best_id = 0
        best_score = -1.0
        best_util = 0
        best_util_acc = -1.0
        for sid in skills:
            mv = self.moves.get(int(sid))
            if not mv:
                continue
            power = mv.get("power") or 0
            acc = mv.get("accuracy") or 100
            if power <= 0:
                # 变化类技能：仅在无伤害技能时作为兜底
                if acc > best_util_acc:
                    best_util_acc = acc
                    best_util = int(sid)
                continue
            f = self.factor(mv.get("type_name") or "", opp_attr)
            score = power * f * (acc / 100.0) + (mv.get("priority") or 0) * 5
            if mv.get("musthit"):
                score += 14.0
            try:
                if (opp_species and int(opp_species) in self.matchup_threats):
                    if f >= 1.25:
                        score += 25.0
                    elif f < 0.75:
                        score -= 15.0
            except Exception:                  # noqa: BLE001
                pass
            _atknum2 = int(mv.get("atknum") or 0)
            if _atknum2 > 1:
                score += min(10.0, 4.0 * _atknum2)
            try:
                if self.kb is not None:
                    score += self.skill_bonus(sid, None)
            except Exception:                      # noqa: BLE001
                pass
            if score > best_score:
                best_score = score
                best_id = int(sid)
        if best_id:
            return best_id
        return best_util or int(skills[0])

    def ranked_skills(self, pet, opp_species=0, ctx=None):
        """按威力×属性克制×命中(+技能效果与实时战场态加分)排序技能，返回 [(skill_id, pp, score), ...]
        （跳过 PP<=0 的纯变化技；ctx 可包含 my_hp_ratio/opp_hp_ratio/opp_soul/
        allow_fifth/opp_has_shield/opp_has_barrier/opp_has_immune/opp_immune_abn_now/
        opp_boosted/opp_zero_dmg/my_blind/my_bound/my_has_debuff/speed_edge）。"""
        if not self.loaded:
            self.load()
        opp_attr = self.attr_of(opp_species) if opp_species else ""
        _ctx = ctx or {}
        _allow_fifth = bool(_ctx.get("allow_fifth"))
        _my_bound = bool(_ctx.get("my_bound"))
        _my_blind = bool(_ctx.get("my_blind"))
        _my_debuff = bool(_ctx.get("my_has_debuff"))
        _opp_shield = bool(_ctx.get("opp_has_shield"))
        _opp_barrier = bool(_ctx.get("opp_has_barrier"))
        _opp_immune = bool(_ctx.get("opp_has_immune") or _ctx.get("opp_zero_dmg"))
        _opp_imm_abn = bool(_ctx.get("opp_immune_abn") or _ctx.get("opp_immune_abn_now"))
        _opp_blv = int(_ctx.get("opp_battle_lv") or (2 if _ctx.get("opp_boosted") else 0))
        _opp_boosted = bool(_ctx.get("opp_boosted") or _opp_blv > 0)
        _my_blv = int(_ctx.get("my_battle_lv") or 0)
        _opp_turn_buff = bool(_ctx.get("opp_has_turn_buff"))
        _combo_payoff = bool((_ctx.get("just_stripped") or _ctx.get("just_buffed"))
                             and _opp_blv <= 0 and not _opp_immune)
        out = []
        for sid in _pet_skill_ids(pet, allow_fifth=_allow_fifth):
            mv = self.moves.get(int(sid or 0))
            if not mv:
                continue
            power = mv.get("power") or 0
            pp = mv.get("pp") or 0
            if power <= 0 or pp <= 0:
                continue
            acc = mv.get("accuracy") or 100
            f = self.factor(mv.get("type_name") or "", opp_attr)
            _prio = int(mv.get("priority") or 0)
            score = power * f * (acc / 100.0) + (0 if _my_bound else _prio * 5)
            # v1.4.8 速度线 + AI Phase D 先制收割：已知先手/后手与对手残血时影响技能选择（束缚状态下先制失效）
            _edge = int(_ctx.get("speed_edge") or 0)
            _opp_hr = _ctx.get("opp_hp_ratio")
            if not _my_bound:
                if _edge < 0 and _prio > 0:
                    score += 18.0
                elif _edge > 0 and _prio > 0:
                    score += 4.0
                if (_opp_hr is not None and float(_opp_hr) <= 0.30
                        and _prio > 0 and power >= 60 and f >= 0.75):
                    _ohr_f = float(_opp_hr)
                    if _edge <= 0:
                        score += (48.0 if power >= 75 else 30.0) * (1.0 if _ohr_f <= 0.22 else 0.75)
                    else:
                        score += 18.0
            # v1.6.2 对手换宠预测：优先选择能打中预测目标的技能
            _osp = float(_ctx.get("opp_switch_prob") or 0)
            _otg = _ctx.get("opp_pred_targets") or []
            if _osp >= 0.35 and _otg:
                try:
                    _ta = self.attr_of(int(_otg[0]))
                    if _ta:
                        _f2 = self.factor(mv.get("type_name") or "", _ta)
                        score += (_f2 - f) * _osp * float(power) * 0.35
                except Exception:              # noqa: BLE001
                    pass
            if mv.get("musthit"):
                score += 30.0 if _my_blind else 14.0
            elif _my_blind:
                score -= 12.0
            _atknum = int(mv.get("atknum") or 0)
            if _atknum > 1:
                score += min(10.0, 4.0 * _atknum)
            if mv.get("crit"):
                score += 6.0 if _opp_barrier else 2.0
            if _opp_barrier and power >= 130:
                score += 12.0
            if _combo_payoff and power >= 150:
                score += 18.0
            try:
                if (opp_species and int(opp_species) in self.matchup_threats):
                    if f >= 1.25:
                        score += 25.0
                    elif f < 0.75:
                        score -= 15.0
                    if mv.get("musthit"):
                        score += 6.0
            except Exception:                  # noqa: BLE001
                pass
            try:
                if self.kb is not None:
                    _bonus = self.skill_bonus(sid, _ctx)
                    _tags3 = self.skill_tags(sid)
                    _prio_eff = (not _my_bound) and (_prio > 0)
                    if _ctx.get("opp_reduce") and any(
                            t in _tags3 for t in ("附加伤害", "固定伤害", "固伤")):
                        _bonus += 10.0
                    if _opp_imm_abn and "施加异常" in _tags3:
                        _bonus = max(0.0, _bonus - 10.0)
                    # AI Phase A + Phase C: 反滚雪球（先3消强/先3断回合/破盾破罩）决定性战术加权
                    if _opp_shield:
                        if "消除护盾" in _tags3:
                            _bonus += 55.0 + (18.0 if _prio_eff else 0.0)
                        elif any(t in _tags3 for t in ("附加伤害", "固定伤害", "固伤", "消除回合")):
                            _bonus += 32.0 + (10.0 if _prio_eff else 0.0)
                        else:
                            score *= 0.80
                    if _opp_barrier and "消除护罩" in _tags3:
                        _bonus += 55.0 + (18.0 if _prio_eff else 0.0)
                    if _opp_immune:
                        if any(t in _tags3 for t in ("消除回合", "效果无效")):
                            _bonus += 65.0 + (22.0 if _prio_eff else 0.0)
                        elif any(t in _tags3 for t in ("附加伤害", "固定伤害", "固伤")):
                            _bonus += 35.0
                        elif not _opp_imm_abn and "施加异常" in _tags3:
                            _bonus += 18.0
                        else:
                            score *= 0.65
                    elif _opp_turn_buff and any(t in _tags3 for t in ("消除回合", "效果无效")):
                        _bonus += 24.0 + (10.0 if _prio_eff else 0.0)
                    if _opp_boosted and any(t in _tags3 for t in ("消除强化", "吸强", "消强", "强化反转")):
                        if _opp_blv >= 5:
                            _bonus += 75.0 + (25.0 if _prio_eff else 0.0)
                        elif _opp_blv >= 2:
                            _bonus += 48.0 + (22.0 if _prio_eff else 0.0)
                        else:
                            _bonus += 24.0 + (10.0 if _prio_eff else 0.0)
                        if "强化反转" in _tags3:
                            _bonus += 10.0
                    if _my_blv <= -2 and any(t in _tags3 for t in ("解除弱化", "弹弱", "强化")):
                        _bonus += 22.0
                    if _my_debuff and any(t in _tags3 for t in ("解除弱化", "恢复", "吸血")):
                        _bonus += 10.0
                    score += _bonus
            except Exception:                      # noqa: BLE001
                pass
            out.append((int(sid), int(pp), score))
        out.sort(key=lambda x: x[2], reverse=True)
        return out

    # ---------- BP 选宠/禁宠（利用对手宠物属性） ----------
    def attr_of_pet(self, pet):
        """宠物属性：我方宠物用 id，对手宠物只有 species 字段。"""
        if not pet:
            return ""
        try:
            a = self.attr_of(pet.get("species") or 0)
            if a:
                return a
        except Exception:                          # noqa: BLE001
            pass
        return self.attr_of(pet.get("id") or 0)

    def opp_threat(self, opp_pet, our_attr):
        """对手宠物对我方某属性的威胁（对手技能不可见，按 150 威力估算）。"""
        qa = self.attr_of_pet(opp_pet)
        if not qa or not our_attr:
            return 0.0
        try:
            _osp = int(opp_pet.get("species") or 0)
            _omon = self._mon(_osp)
            if self.kb is not None:
                _osoul = self.effective_soul_score(_osp)
                _lm = self.likely_moves(_osp)
                _atk_type = _lm.get("best_type") or qa
                _pw = _lm.get("best_power") or 150
                _base = _pw * self.factor(_atk_type, our_attr)
                if _lm.get("has_control"):
                    _base *= 1.12
                if _lm.get("has_priority") and _pw >= 80:
                    _base *= 1.05
                return (_base + 25.0 * _osoul
                        + 0.8 * ((_omon.get("spe") or 0)
                                 + max(_omon.get("atk") or 0,
                                       _omon.get("spa") or 0)))
        except Exception:                          # noqa: BLE001
            pass
        return 150.0 * self.factor(qa, our_attr)

    def select_bans(self, opp_pets, our_attrs, n=3):
        """禁对手：优先禁“克制我方阵容、且我方难打”的对手精灵。"""
        scored = []
        for p in (opp_pets or []):
            oa = self.attr_of(p.get("species") or 0)
            if not oa:
                scored.append((0.0, p.get("catchTime") or 0))
                continue
            n_ua = max(1, len(our_attrs or []))
            inc = sum(self.factor(oa, ua) for ua in (our_attrs or [])) / n_ua
            hard = sum(1.0 / max(0.25, self.factor(ua, oa)) for ua in (our_attrs or [])) / n_ua
            danger = inc + 0.3 * hard
            scored.append((danger, p.get("catchTime") or 0))
        scored.sort(reverse=True)
        return [ct for _s, ct in scored[:n] if ct]

    def select_team(self, pets, opp_attrs, need, exclude=()):
        """选我方出战：技能对对手属性的克制 + 自身抗性 + 基础强度。"""
        exclude = set(exclude or ())
        opp_attrs = [a for a in (opp_attrs or []) if a]
        scored = []
        for p in (pets or []):
            ct = p.get("catchTime")
            if not ct or ct in exclude:
                continue
            pa = self.attr_of(p.get("id") or 0)
            atk_best = 0.0
            for sid, _pp, _score in self.ranked_skills(p):
                mv = self.moves.get(int(sid)) or {}
                mt = mv.get("type_name") or pa
                f = (sum(self.factor(mt, oa) for oa in opp_attrs) / len(opp_attrs)
                     if opp_attrs else 1.0)
                atk_best = max(atk_best, (mv.get("power") or 0) * f)
            def_f = (sum(self.factor(oa, pa) for oa in opp_attrs) / len(opp_attrs)
                     if opp_attrs else 1.0)
            score = atk_best + 60.0 / max(0.5, def_f) + self.pet_score(p) * 0.2
            scored.append((score, ct))
        scored.sort(reverse=True)
        return [ct for _s, ct in scored[:need]]


    # ------------------------------------------------------------------
    # 6v6 策略增强（v2）
    # ------------------------------------------------------------------
    def _atk_best_dmg(self, pet, target_attr, allow_fifth=True):
        """宠物对某属性的期望最高伤害（威力×克制×命中；BP 评估允许纳入已有第 5 技）。"""
        if not pet:
            return 0.0
        pa = self.attr_of(pet.get("id") or 0)
        best = 0.0
        try:
            _ctx_bp = {"allow_fifth": True} if allow_fifth else None
            ranked = self.ranked_skills(pet, ctx=_ctx_bp) or []
        except Exception:                                   # noqa: BLE001
            ranked = [(sid, 0, 0) for sid in (pet.get("skills") or [])]
        for row in ranked:
            sid = int(row[0] if isinstance(row, (tuple, list)) else row)
            mv = self.moves.get(sid) or {}
            pw = int(mv.get("power") or 0)
            if pw <= 0:
                continue
            f = self.factor(mv.get("type_name") or pa, target_attr)
            acc = float(mv.get("accuracy") or 100) / 100.0
            dmg = pw * f * acc
            if dmg > best:
                best = dmg
        return best

    def select_bans_v2(self, opp_pets, our_team_pets, n, protect_pets=None):
        """6v6/3v3 禁宠 v2：按“威胁大、我们难解”排序，并做类型多样化。"""
        opp = [q for q in (opp_pets or []) if q]
        ours = [p for p in (our_team_pets or []) if p]
        if not opp:
            return []
        if not ours:
            return [q.get("catchTime") for q in opp[:n]]
        our_attrs = [self.attr_of(p.get("id") or 0) for p in ours]
        scored = []
        for q in opp:
            qa = self.attr_of_pet(q)
            dmg = [self.opp_threat(q, oa) for oa in our_attrs]
            threat = (sum(dmg) / len(dmg)) + 0.6 * max(dmg)
            answers = [self._atk_best_dmg(p, qa) for p in ours]
            answer = sum(answers) / max(1, len(answers))
            score = threat / (answer + 80.0)
            # 对手魂印强度：魂印强的对手更值得禁
            try:
                _osp = int(q.get("species") or 0)
                _omon = self._mon(_osp)
                if self.kb is not None:
                    _osoul = self.effective_soul_score(_osp)
                    score *= (1.0 + 0.25 * _osoul)
                # 对手种族速度/攻击高 → 威胁更高
                score *= (1.0 + 0.0015 * ((_omon.get("spe") or 0)
                                          + max(_omon.get("atk") or 0,
                                                _omon.get("spa") or 0)))
            except Exception:                      # noqa: BLE001
                pass
            # 保护核心：记录“核心对该对手的输出”，后续做归一化加权
            _core_ans = None
            protect = [p for p in (protect_pets or []) if p]
            if protect:
                try:
                    _core_ans = sum(self._atk_best_dmg(p, qa) for p in protect) / len(protect)
                except Exception:                  # noqa: BLE001
                    _core_ans = None
            scored.append([score, q.get("catchTime"), qa, _core_ans])

        # 核心保护归一化：核心最难打（输出最低）的对手，禁选优先级最高（最多 1.5 倍）
        if protect_pets:
            _ans = [r[3] for r in scored if r[3] is not None]
            _max_ans = max(_ans) if _ans else 0.0
            if _max_ans > 0:
                for r in scored:
                    if r[3] is not None:
                        r[0] *= (1.0 + 0.5 * max(0.0, 1.0 - r[3] / _max_ans))
        picked = []
        used_attrs = []
        while len(picked) < n and scored:
            best = None
            for row in scored:
                pen = 0.85 if row[2] in used_attrs else 1.0
                val = row[0] * pen
                if best is None or val > best[0]:
                    best = (val, row[1], row[2])
            if best is None:
                break
            picked.append(best[1])
            used_attrs.append(best[2])
            scored = [r for r in scored if r[1] != best[1]]
        return [ct for ct in picked if ct]

    def likely_moves(self, species_id):
        """预测对手最可能的 4~5 个技能（v1.5.2：具体技能列表 + 威胁评分，含皮肤回溯）。"""
        if not self.loaded:
            self.load()
        _sp = self.resolve_species_id(species_id)
        if _sp in self._likely_moves:
            return self._likely_moves[_sp]
        res = {"best_power": 150, "best_type": "", "has_control": False,
               "has_heal": False, "has_priority": False,
               "has_immunity": False, "moves": []}
        mon = self.monsters.get(_sp) or {}
        skills = []
        for tok in (mon.get("skills") or "").replace(",", " ").split():
            try:
                skills.append(int(tok))
            except ValueError:
                continue
        if not skills:
            self._likely_moves[_sp] = res
            return res
        _tag_w = {"施加异常": 14.0, "效果无效": 9.0, "恢复": 8.0,
                  "护盾": 7.0, "免疫异常": 7.0, "免伤": 7.0, "强化": 7.0,
                  "增伤": 7.0, "消除强化": 6.0, "弱化": 6.0, "吸血": 6.0,
                  "先制": 5.0, "减伤": 5.0, "消除回合": 5.0,
                  "致命一击": 4.0, "解除异常": 4.0}
        cand = []
        best_p = 0
        for sid in skills:
            mv = self.moves.get(sid)
            if not mv:
                continue
            pw = int(mv.get("power") or 0)
            acc = float(mv.get("accuracy") or 100)
            _raw_pri = int(mv.get("priority") or 0)
            if _raw_pri > 2147483647:
                _raw_pri -= 4294967296
            elif _raw_pri > 32767:
                _raw_pri -= 65536
            pri = _raw_pri
            tags = []
            if self.kb is not None:
                try:
                    tags = list(self.skill_tags(sid) or [])
                except Exception:          # noqa: BLE001
                    tags = []
            score = pw * (acc / 100.0)
            if pri > 0:
                score += 12.0 + 3.0 * pri
            for _t in tags:
                score += _tag_w.get(_t, 0.0)
            if "免疫异常" in tags or "护盾" in tags:
                res["has_immunity"] = True
            if "恢复" in tags:
                res["has_heal"] = True
            if "施加异常" in tags:
                res["has_control"] = True
            if pri > 0:
                res["has_priority"] = True
            if pw > best_p:
                best_p = pw
                res["best_power"] = pw
                res["best_type"] = mv.get("type_name") or ""
            cand.append({"id": int(sid), "name": mv.get("name") or "",
                         "power": pw, "type_name": mv.get("type_name") or "",
                         "accuracy": acc, "priority": pri,
                         "tags": tags,
                         "score": round(score, 1)})
        cand.sort(key=lambda x: -x["score"])
        res["moves"] = cand[:5]
        self._likely_moves[_sp] = res
        return res

    def threat_profile(self, opp_species, my_pet=None):
        """对手对我的威胁画像：预测技能 + 属性克制后的最大承伤/控制/回复/先制。"""
        if not self.loaded:
            self.load()
        lm = self.likely_moves(opp_species) if opp_species else {}
        my_id = (my_pet or {}).get("id") or 0
        my_attr = self.attr_of(my_id) if my_id else ""
        inc, inc_type, inc_skill = 0.0, "", 0
        for m in (lm.get("moves") or []):
            pw = float(m.get("power") or 0)
            if pw <= 0:
                continue
            f = self.factor(m.get("type_name") or "", my_attr) if my_attr else 1.0
            v = pw * f * (float(m.get("accuracy") or 100) / 100.0)
            if v > inc:
                inc = v
                inc_type = m.get("type_name") or ""
                inc_skill = int(m.get("id") or 0)
        return {"incoming": round(inc, 1), "incoming_type": inc_type,
                "incoming_skill": inc_skill,
                "control": bool(lm.get("has_control")),
                "heal": bool(lm.get("has_heal")),
                "priority": bool(lm.get("has_priority")),
                "immunity": bool(lm.get("has_immunity")),
                "moves": lm.get("moves") or []}

    def predict_opp_switch(self, opp_species_cur, opp_team, my_pet,
                           opp_hp_ratio=1.0):
        """v1.6.2 对手换宠预测。

        根据当前对位/血量/我方威胁，估计对手换人概率，并给出最可能的 3 个目标。
        返回 {"prob": 0~0.95, "targets": [species...], "reason": "..."}。
        """
        if not self.loaded:
            self.load()
        try:
            cur = int(opp_species_cur or 0)
        except (TypeError, ValueError):
            return {"prob": 0.0, "targets": [], "reason": ""}
        if not cur:
            return {"prob": 0.0, "targets": [], "reason": ""}
        my_id = int((my_pet or {}).get("id") or 0)
        my_attr = self.attr_of(my_id) if my_id else ""
        opp_attr = self.attr_of(cur)
        my_out = self.factor(my_attr, opp_attr) if (my_attr and opp_attr) else 1.0
        their_out = self.factor(opp_attr, my_attr) if (my_attr and opp_attr) else 1.0
        try:
            _ohp = max(0.0, min(1.0, float(opp_hp_ratio)))
        except (TypeError, ValueError):
            _ohp = 1.0
        their_threat = 0.0
        my_threat = 0.0
        try:
            their_threat = float(
                self.threat_profile(cur, {"id": my_id}).get("incoming") or 0)
        except Exception:                  # noqa: BLE001
            their_threat = 0.0
        try:
            if my_pet and opp_attr:
                my_threat = float(self._atk_best_dmg(my_pet, opp_attr) or 0)
            elif my_attr and opp_attr:
                my_threat = 150.0 * my_out
        except Exception:                  # noqa: BLE001
            my_threat = 0.0
        reason = []
        prob = 0.0
        if their_out < 0.80 and my_out >= 1.20:
            prob += 0.38
            reason.append("当前宠被克制")
        elif my_out >= 1.50:
            prob += 0.22
            reason.append("对位劣势")
        if _ohp < 0.40:
            prob += 0.22
            reason.append("残血")
        if my_threat >= 160:
            prob += 0.16
            reason.append("我方伤害威胁高")
        if their_threat >= 180 and _ohp >= 0.35:
            prob -= 0.12
        # 对手当前速度不占优：略微提高换人倾向（基础速度估算，含皮肤回溯）
        try:
            _cur_spd = int(self._mon(cur).get("spe") or 0)
            _my_spd = int(self._mon(my_id).get("spe") or 0)
            if _my_spd and _cur_spd and _my_spd > _cur_spd:
                prob += 0.08
                reason.append("我方先手")
        except Exception:                  # noqa: BLE001
            pass
        prob = min(0.95, max(0.0, prob))
        targets = []
        try:
            _my_speed = int(self._mon(my_id).get("spe") or 0)
            for x in (opp_team or []):
                try:
                    sp = int(x or 0)
                except (TypeError, ValueError):
                    continue
                if not sp or sp == cur:
                    continue
                ta = self.attr_of(sp)
                if not ta:
                    continue
                out = self.factor(ta, my_attr) if my_attr else 1.0
                inc = self.factor(my_attr, ta) if my_attr else 1.0
                sc = out * 2.0 - inc * 1.1
                try:
                    _sp_spd = int(self._mon(sp).get("spe") or 0)
                    if _my_speed and _sp_spd > _my_speed:
                        sc += 0.15
                except Exception:          # noqa: BLE001
                    pass
                targets.append((round(sc, 3), sp))
            targets.sort(key=lambda x: -x[0])
        except Exception:                  # noqa: BLE001
            targets = []
        return {"prob": round(prob, 2),
                "targets": [sp for _s, sp in targets[:3]],
                "reason": "、".join(reason)}

    def soul_modifiers(self, species_id):
        """魂印数值化：从魂印文本抽取 减伤%/增伤%/回复比例/免疫异常/复活。"""
        if not self.loaded:
            self.load()
        _sp = self.resolve_species_id(species_id)
        if _sp in self._soul_mods:
            return self._soul_mods[_sp]
        mods = {"reduce_pct": 0, "boost_pct": 0, "heal_frac": 0.0,
                "immune_abn": False, "revive": False}
        texts = []
        try:
            if self.kb is not None:
                _ksp = self.kb.resolve_species_id(_sp)
                texts = list(self.kb.pet_souls.get(_ksp) or [])
                if not texts:
                    nm = self._mon(_sp).get("name") or ""
                    texts = [(r.get("text") or "") for r in self.kb.soul_records(nm)]
        except Exception:                      # noqa: BLE001
            texts = []
        joined = "\n".join(texts)
        import re as _re
        for m in _re.finditer(r"(?:减少|降低)(?:自身受到(?:的)?伤害|受到的伤害|伤害)?(\d{1,3})%", joined):
            mods["reduce_pct"] = max(mods["reduce_pct"], int(m.group(1)))
        for m in _re.finditer(r"(?:提升|增加|提高)(?:自身造成(?:的)?伤害|造成的伤害)(\d{1,3})%", joined):
            mods["boost_pct"] = max(mods["boost_pct"], int(m.group(1)))
        for m in _re.finditer(r"恢复(?:自身)?(?:最大体力|体力)的?1/(\d)", joined):
            try:
                mods["heal_frac"] = max(mods["heal_frac"], 1.0 / int(m.group(1)))
            except ZeroDivisionError:
                pass
        mods["immune_abn"] = any(k in joined for k in ("免疫异常", "免疫所有异常", "免疫受到的异常"))
        mods["revive"] = any(k in joined for k in ("保留1点", "复活", "免死"))
        self._soul_mods[_sp] = mods
        return mods

    def moveset_score(self, pet, opp_attrs=None):
        """技能4格组合评分：克制输出 + 属性覆盖 + 必中/先制/连击 + 属性技多样性。"""
        if not self.loaded:
            self.load()
        skills = _pet_skill_ids(pet)
        if not skills:
            return 0.0
        opp_attrs = [a for a in (opp_attrs or []) if a]
        dmg_score = 0.0
        types = set()
        best_hit = 0
        has_util = set()
        for sid in skills:
            mv = self.moves.get(int(sid)) or {}
            power = int(mv.get("power") or 0)
            if power > 0:
                t = mv.get("type_name") or self.attr_of(pet.get("id") or 0)
                types.add(t)
                f = 1.0
                if opp_attrs:
                    f = sum(self.factor(t, a) for a in opp_attrs) / len(opp_attrs)
                dmg_score = max(dmg_score, power * f)
                if mv.get("musthit"):
                    best_hit += 6.0
                _an = int(mv.get("atknum") or 0)
                if _an > 1:
                    best_hit += min(6.0, 2.0 * _an)
                if int(mv.get("priority") or 0) > 0:
                    best_hit += 4.0
            else:
                if self.kb is not None:
                    try:
                        tags = self.skill_tags(sid)
                        for _t in tags:
                            has_util.add(_t)
                    except Exception:              # noqa: BLE001
                        pass
        util_bonus = 0.0
        for key, w in (("恢复", 8.0), ("施加异常", 8.0), ("强化", 5.0),
                       ("护盾", 6.0), ("减伤", 5.0), ("免疫异常", 6.0),
                       ("消除强化", 4.0), ("附加伤害", 4.0)):
            if key in has_util:
                util_bonus += w
        coverage = 4.0 * (len(types) - 1) if len(types) > 1 else 0.0
        return dmg_score + best_hit + util_bonus + coverage

    _STYLE_NAMES = ("速攻", "耐久消耗", "控制", "爆发", "复活")

    def opp_style(self, opp_pets):
        """对手战术风格识别：速攻/耐久消耗/控制/爆发/复活。"""
        if not self.loaded:
            self.load()
        opp = [q for q in (opp_pets or []) if q]
        counts = {k: 0 for k in self._STYLE_NAMES}
        n = 0
        for q in opp:
            _sp = int(q.get("species") or 0)
            mon = self._mon(_sp)
            spd = mon.get("spe") or 0
            hp = mon.get("hp") or 0
            dfn = (mon.get("def") or 0) + (mon.get("spd") or 0)
            off = max(mon.get("atk") or 0, mon.get("spa") or 0)
            tr = self.soul_traits(_sp) if hasattr(self, "soul_traits") else {}
            try:
                if tr.get("revive"):
                    counts["复活"] += 1
                if tr.get("control"):
                    counts["控制"] += 1
                if tr.get("boost") and (off >= 140 or tr.get("priority")):
                    counts["爆发"] += 1
            except Exception:                      # noqa: BLE001
                pass
            if spd >= 145 and off >= 145:
                counts["速攻"] += 1
            if hp >= 165 and dfn >= 225:
                counts["耐久消耗"] += 1
            n += 1
        if n <= 0:
            return "未知", counts
        # 风格判定优先级：控制 > 复活 > 耐久消耗 > 爆发 > 速攻 > 均衡
        _need = max(2, int(round(n * 0.4)))
        for _k in ("控制", "复活", "耐久消耗", "爆发", "速攻"):
            if counts[_k] >= _need:
                return _k, counts
        if counts["复活"] >= 2 and counts["控制"] >= 1:
            return "复活", counts
        return "均衡", counts

    def soul_traits(self, species_id):
        """精灵魂印/画像特征：优先官方魂印（petEffectIcons+effectIcon），回退名称索引，再回退技能池自动推断。"""
        if not self.loaded:
            self.load()
        try:
            if self.kb is not None:
                tr = self.kb.soul_traits(species_id)
                if any(tr.values()):
                    return tr
                nm = self._mon(species_id).get("name") or ""
                if nm:
                    tr2 = self.kb.soul_traits_by_name(nm)
                    if any(tr2.values()):
                        return tr2
                lm = self.likely_moves(species_id)
                sids = [int(m.get("id") or 0) for m in (lm.get("moves") or []) if m.get("id")]
                if sids:
                    tr3 = self.kb.infer_traits_from_skills(sids)
                    if any(tr3.values()):
                        return tr3
                return tr
        except Exception:                          # noqa: BLE001
            pass
        return {}

    def _opp_score(self, q):
        """对手宠物综合强度（官方/推断魂印 + 种族值，含皮肤回溯）。"""
        try:
            _sp = int(q.get("species") or 0)
            _mon = self._mon(_sp)
            _soul = self.effective_soul_score(_sp) if self.kb is not None else 0.0
            return (_soul * 20.0 + (_mon.get("hp") or 0) * 0.2
                    + max(_mon.get("atk") or 0, _mon.get("spa") or 0) * 0.35
                    + (_mon.get("spe") or 0) * 0.35)
        except Exception:                          # noqa: BLE001
            return 0.0

    def counter_core(self, our_pets, opp_pets, exclude=()):
        """压轴核心：选对“对手前两威胁”克制输出最高的宠（并列时取 pet_score 高者）。"""
        ours = [p for p in (our_pets or [])
                if p and p.get("catchTime") and p["catchTime"] not in set(exclude or ())]
        opp = [q for q in (opp_pets or []) if q]
        if not ours or not opp:
            return 0
        _th = sorted(opp, key=lambda q: self._opp_score(q), reverse=True)[:2]
        attrs = [self.attr_of_pet(q) for q in _th if self.attr_of_pet(q)]
        if not attrs:
            return 0
        best = None
        for p in ours:
            dmg = sum(self._atk_best_dmg(p, a) for a in attrs) / len(attrs)
            val = dmg + self.pet_score(p) * 0.25
            if best is None or val > best[0]:
                best = (val, p["catchTime"])
        return best[1] if best else 0

    def select_bans_search(self, opp_pets, our_pets, n, need=3, exclude=(),
                           avoid=()):
        """搜索式禁选（Phase B）：先按威胁预筛高威胁候选避免 6v6 组合截断漏禁后排神宠，
        再枚举禁选组合并结合我方真实可用池（扣减预测被禁 avoid）与未覆盖威胁惩罚选最优解。"""
        import itertools
        import math
        opp = [q for q in (opp_pets or []) if q and q.get("catchTime")]
        ours = [p for p in (our_pets or []) if p and p.get("catchTime")]
        exclude = set(exclude or ())
        avoid_set = set(avoid or ())
        if not opp or not ours or n <= 0:
            return []
        n = min(n, max(0, len(opp) - need))
        if n <= 0:
            return []
        if n >= len(opp):
            return [q["catchTime"] for q in opp]
        # 6v6 C(12,3)=220 会超出上限：按综合威胁预筛 Top-K 候选（n=3 时 K=9 -> C(9,3)=84）
        cand_indices = list(range(len(opp)))
        if math.comb(len(opp), n) > 120:
            _our_avail = [p for p in ours if p["catchTime"] not in exclude] or ours
            _our_attrs = [self.attr_of(p.get("id") or 0) for p in _our_avail]
            def _rank_opp(idx):
                q = opp[idx]
                qa = self.attr_of_pet(q)
                _th = (sum(self.opp_threat(q, oa) for oa in _our_attrs) / max(1, len(_our_attrs))) if _our_attrs else 0.0
                _ans = max((self._atk_best_dmg(p, qa) for p in _our_avail), default=0.0)
                return self._opp_score(q) + _th * 0.45 - _ans * 0.25
            cand_indices.sort(key=_rank_opp, reverse=True)
            _k = 9 if n >= 3 else (15 if n == 2 else 20)
            cand_indices = cand_indices[:max(n + 1, min(len(opp), _k))]
        best = None
        try:
            combos = list(itertools.combinations(cand_indices, n))
        except Exception:                          # noqa: BLE001
            combos = []
        if len(combos) > 120:
            combos = combos[:120]
        for combo in combos:
            banned = {opp[i]["catchTime"] for i in combo}
            rest = [q for q in opp if q["catchTime"] not in banned]
            if not rest:
                continue
            # 我方选人（仅排除己方 exclude，并将对手可能禁掉的 avoid 降低权重）
            picks = self.select_team_v2(ours, rest, need,
                                        exclude=list(exclude),
                                        avoid=list(avoid_set))
            if not picks:
                continue
            pick_pets = [p for p in ours if p["catchTime"] in picks]
            # 我方质量：平均克制输出 + 核心强度
            _quality = 0.0
            for p in pick_pets:
                _atk = sum(self._atk_best_dmg(p, self.attr_of_pet(q)) for q in rest) / max(1, len(rest))
                _quality += _atk + self.pet_score(p) * 0.10
            _quality /= max(1, len(pick_pets))
            # 对手剩余威胁：最高的两只 + 最难反制（无强解）单宠惩罚
            _threats = []
            _uncovered = 0.0
            for q in rest:
                _qa = self.attr_of_pet(q)
                _os = self._opp_score(q)
                _ans = max((self._atk_best_dmg(p, _qa) for p in pick_pets), default=0.0)
                _res_t = _os / (1.0 + _ans / 220.0)
                _threats.append(_res_t)
                if _ans < 160.0:
                    _uncovered = max(_uncovered, _res_t * (1.0 - _ans / 160.0))
            _threats.sort(reverse=True)
            _resid = (_threats[0] if _threats else 0.0) + 0.5 * (
                _threats[1] if len(_threats) > 1 else 0.0) + 0.35 * _uncovered
            val = _quality * 1.0 - _resid * 0.55
            if best is None or val > best[0]:
                best = (val, [q["catchTime"] for q in opp if q["catchTime"] in banned])
        return best[1] if best else []

    def minimax_lead(self, our_team_pets, opp_team_pets, core_ct=0, speeds=None):
        """首发（Phase B）：最坏情况攻防比 + 速度先手优势 + 抗控对位 + 核心保留权重。"""
        ours = [p for p in (our_team_pets or []) if p]
        opp = [q for q in (opp_team_pets or []) if q]
        if not ours:
            return 0
        if not opp:
            return ours[0].get("catchTime") or 0
        best = None
        # 对手威胁权重：速度+攻击+魂印强的更可能首发，给更高权重
        _wlist = [1.0 + self._opp_score(q) / 800.0 for q in opp]
        _opp_traits = [self.soul_traits(q.get("species") or 0) for q in opp]
        _opp_lm = [self.likely_moves(q.get("species") or 0) for q in opp]
        for p in ours:
            pct = p.get("catchTime") or 0
            pid = p.get("id") or 0
            pa = self.attr_of(pid)
            my_tr = self.soul_traits(pid)
            my_imm_abn = bool(my_tr.get("immune_abn"))
            my_prio = bool(my_tr.get("priority"))
            if not (my_imm_abn and my_prio) and self.kb is not None:
                for _sid in _pet_skill_ids(p, allow_fifth=True):
                    _tgs = self.skill_tags(_sid)
                    if "免疫异常" in _tgs:
                        my_imm_abn = True
                    if "先制" in _tgs or int((self.moves.get(_sid) or {}).get("priority") or 0) > 0:
                        my_prio = True
            my_spe = int(self._mon(pid).get("spe") or 0)
            my_real_spd = int((speeds or {}).get(pct) or 0) if speeds else 0
            worst = 0.0
            for q, _w, _qtr, _qlm in zip(opp, _wlist, _opp_traits, _opp_lm):
                qsp = int(q.get("species") or 0)
                qa = self.attr_of_pet(q)
                atk = self._atk_best_dmg(p, qa)
                oppatk = self.opp_threat(q, pa)
                ratio = (atk + 1.0) / (oppatk + 1.0)
                # 速度先手/后手修正
                _spd_edge = 0
                if my_real_spd and qsp:
                    try:
                        import speed_data as _SDl
                        _spd_edge = int(_SDl.speed_edge(my_real_spd, qsp)[0])
                    except Exception:              # noqa: BLE001
                        _spd_edge = 0
                if not _spd_edge and my_spe and qsp:
                    _qspe = int(self._mon(qsp).get("spe") or 0)
                    if _qspe:
                        _spd_edge = 1 if my_spe > _qspe + 3 else (-1 if _qspe > my_spe + 3 else 0)
                if _spd_edge > 0:
                    ratio *= 1.12
                elif _spd_edge < 0:
                    ratio *= 0.92
                bad = _w / max(ratio, 0.05)
                # 对手具强控场且我方无免控 -> 首发风险上升；我方具免控或先制 -> 风险略降
                if (_qtr.get("control") or _qlm.get("has_control")) and not my_imm_abn:
                    bad *= 1.18
                elif my_imm_abn or my_prio:
                    bad *= 0.92
                if bad > worst:
                    worst = bad
            if core_ct and pct == core_ct and len(ours) > 1:
                worst *= 1.12
            if best is None or worst < best[0]:
                best = (worst, pct)
        return best[1] if best else (ours[0].get("catchTime") or 0)

    def select_team_v2(self, pets, opp_team_pets, need, exclude=(), core_ct=0,
                       style="", avoid=()):
        """出战选人 v2（Phase B 边际覆盖）：逐只迭代挑选，优先补齐对手高威胁未覆盖缺口并避免弱点扎堆。"""
        exclude = set(exclude or ())
        avoid_set = set(avoid or ())
        ours = [p for p in (pets or [])
                if p and p.get("catchTime") and p["catchTime"] not in exclude]
        opp = [q for q in (opp_team_pets or []) if q]
        if not ours:
            return []
        opp_attrs = [self.attr_of_pet(q) for q in opp] or [""]
        opp_weights = [max(1.0, 1.0 + self._opp_score(q) / 400.0) for q in opp]
        base_rows = []
        for p in ours:
            ct = p.get("catchTime")
            pa = self.attr_of(p.get("id") or 0)
            dmg_vec = [self._atk_best_dmg(p, oa) for oa in opp_attrs]
            atk = sum(dmg_vec) / max(1, len(dmg_vec))
            # 按对手威胁加权：对我方威胁最大的前两只权重更高
            _threats = [self.opp_threat(q, pa) for q in opp]
            if _threats:
                _sorted = sorted(_threats, reverse=True)
                _cut = _sorted[1] if len(_sorted) > 1 else _sorted[0]
                _w = sum(1.5 if t >= _cut else 1.0 for t in _threats)
                atk = sum((1.5 if t >= _cut else 1.0) * d
                          for t, d in zip(_threats, dmg_vec)) / max(_w, 1.0)
                defn = sum((1.5 if t >= _cut else 1.0) * t
                           for t in _threats) / max(_w, 1.0)
            else:
                defn = 0.0
            score = atk + 150.0 / (defn + 120.0) + self.pet_score(p) * 0.28
            # v1.9.29：低配凑数宠降权（全技能最高威力 <120 且无强魂印 <12，避免如钢傀挤占主力位；
            # 保留高魂印特殊机制宠如星辰万象·天启星魂）
            try:
                _all_sks = _pet_skill_ids(p, allow_fifth=True)
                _max_pw_all = max((self.move_power(s) for s in _all_sks), default=0)
                _eff_s = self.effective_soul_score(p.get("id") or 0) if self.kb is not None else 0.0
                if _max_pw_all < 120 and _eff_s < 12.0:
                    score -= 180.0
            except Exception:                      # noqa: BLE001
                pass
            # 针对对手战术风格：加点适配宠
            try:
                if style and self.kb is not None:
                    _tr = self.soul_traits(p.get("id") or 0)
                    _sk = _pet_skill_ids(p, allow_fifth=True)
                    _tags = set()
                    for _sid in _sk:
                        _tags |= set(self.skill_tags(_sid))
                    if "控制" in style and _tr.get("immune_abn"):
                        score += 120.0
                    if "控制" in style and "免疫异常" in _tags:
                        score += 60.0
                    if "耐久消耗" in style and any(
                            t in _tags for t in ("附加伤害", "固定伤害", "吸血")):
                        score += 80.0
                    if ("速攻" in style or "爆发" in style) and (
                            "先制" in _tags or "护盾" in _tags or "减伤" in _tags):
                        score += 70.0
                    if "复活" in style and _tr.get("revive"):
                        score += 30.0
            except Exception:                      # noqa: BLE001
                pass
            if ct in avoid_set:
                score -= 260.0          # 预测会被对手禁用的宠：降低优先级
            # 记录该宠被哪些对手属性严重克制（用于防全队弱点扎堆）
            weak_opp = {j for j, oa in enumerate(opp_attrs)
                        if oa and pa and self.factor(oa, pa) >= 1.5}
            base_rows.append({
                "ct": ct, "base": score, "dmg": dmg_vec,
                "weak": weak_opp, "attr": pa,
            })

        # 迭代贪心边际覆盖：每选入一只，更新对手覆盖度并惩罚共享致命弱点
        picked = []
        covered = [0.0] * len(opp)
        weak_counts = {}
        remaining = list(base_rows)
        _target_n = min(int(need or 0), len(remaining))
        for _ in range(_target_n):
            best_idx = 0
            best_val = -1e18
            for idx, r in enumerate(remaining):
                val = r["base"]
                if opp:
                    marg = 0.0
                    for j in range(len(opp)):
                        gain = max(0.0, r["dmg"][j] - covered[j])
                        # 对尚未有 180+ 反制解的高威胁对手给予显著边际覆盖加分
                        if covered[j] < 180.0:
                            marg += gain * opp_weights[j] * 0.22
                    val += marg / max(1, len(opp))
                # 防止 >=2 只已选队友与候选宠同被同一对手属性 1.5x+ 克制
                shared_weak = sum(1 for j in r["weak"] if weak_counts.get(j, 0) >= 2)
                if shared_weak:
                    val -= 28.0 * shared_weak
                if val > best_val:
                    best_val = val
                    best_idx = idx
            chosen = remaining.pop(best_idx)
            picked.append(chosen["ct"])
            for j in range(len(opp)):
                if chosen["dmg"][j] > covered[j]:
                    covered[j] = chosen["dmg"][j]
            for j in chosen["weak"]:
                weak_counts[j] = weak_counts.get(j, 0) + 1
        # 修复 core_ct 行为：若 core_ct 在已选名单中，置尾压轴而非删除
        if core_ct and core_ct in picked and len(picked) > 1:
            picked = [ct for ct in picked if ct != core_ct] + [core_ct]
        return picked

    def best_switch(self, pets, opp_species=0, exclude=(), speeds=None,
                    core_ct=0, opp_controlling=False, hp_map=None):
        """换宠：优先选择对对手属性有优势、自身技能强、且未被禁用的精灵。

        speeds: {catchTime: 我方真实速度}，用于 v1.4.8 速度线加成。
        AI Phase D: 结合第五技能对位威力、免控反制、残血惩罚与核心压轴保护。
        """
        if not self.loaded:
            self.load()
        opp_attr = self.attr_of(opp_species) if opp_species else ""
        excl = set(exclude or ())
        alive_non_core = sum(
            1 for _p in (pets or [])
            if int(_p.get("catchTime") or 0) not in excl
            and (not core_ct or int(_p.get("catchTime") or 0) != int(core_ct))
        )
        _opp_has_ctrl = bool(opp_controlling)
        if not _opp_has_ctrl and opp_species and self.kb is not None:
            try:
                _otr = self.soul_traits(opp_species) or {}
                _olm = self.likely_moves(opp_species) or {}
                _opp_has_ctrl = bool(_otr.get("control") or _olm.get("has_control"))
            except Exception:                      # noqa: BLE001
                pass
        best = 0
        best_score = -1e9
        for pet in pets:
            ct = int(pet.get("catchTime") or 0)
            if ct in excl:
                continue
            my_attr = self.attr_of(pet.get("id") or 0)
            _r5 = self.ranked_skills(
                pet, opp_species,
                ctx={"allow_fifth": _pet_has_fifth(pet)})
            atk = _r5[0][0] if _r5 else self.best_skill(pet, opp_species)
            mv = self.moves.get(int(atk or 0)) or {}
            power = mv.get("power") or 0
            f_atk = self.factor(mv.get("type_name") or my_attr, opp_attr)
            f_def = self.factor(opp_attr, my_attr)
            score = power * f_atk * (mv.get("accuracy") or 100) / 100.0 - power * f_def * 0.5
            score += (self.pet_score(pet) * 0.12)
            try:
                if (opp_species and int(opp_species) in self.matchup_threats):
                    if f_atk >= 1.25:
                        score += 40.0
                    elif f_atk < 0.75:
                        score -= 20.0
                    if f_def < 0.75:
                        score += 10.0
            except Exception:                  # noqa: BLE001
                pass
            try:
                if self.kb is not None:
                    _soul = self.effective_soul_score(pet.get("id") or 0)
                    score += _soul * 3.0
                    if _opp_has_ctrl:
                        _mtr = self.soul_traits(pet.get("id") or 0) or {}
                        if _mtr.get("immune_abn"):
                            score += 24.0
            except Exception:                      # noqa: BLE001
                pass
            # v1.4.8 速度线：换上的宠能先手则加分，稳定后手则减分
            try:
                if speeds and opp_species:
                    import speed_data as _SD
                    _spd = int((speeds or {}).get(ct) or 0)
                    if _spd:
                        _edge, _ = _SD.speed_edge(_spd, int(opp_species))
                        if _edge > 0:
                            score += 12.0
                        elif _edge < 0:
                            score -= 6.0
            except Exception:                      # noqa: BLE001
                pass
            if isinstance(hp_map, dict) and ct in hp_map:
                try:
                    _hr = max(0.0, min(1.0, float(hp_map.get(ct, 1.0))))
                    if _hr < 0.35:
                        score *= (0.60 + 0.40 * _hr)
                except (TypeError, ValueError):
                    pass
            # AI Phase D: 有健康非核心替补时，保留核心宠用于残局压轴
            if core_ct and ct == int(core_ct) and alive_non_core >= 1:
                score -= 8.0 if (f_atk >= 1.5 and f_def <= 1.0) else 28.0
            if score > best_score:
                best_score = score
                best = ct
        return best

    # ---------- v1.4.8 联防/换手 AI（MVP-1） ----------
    def stay_value(self, pet, opp_species=0, speeds=None, hp_ratio=1.0,
                   core=False, opp_hp_ratio=1.0):
        """评估一只精灵“留场”的综合价值（越高越值得留在场上）：

        - 对对手的伤害能力（威力 × 克制 × 命中）
        - 对手打自己的克制程度（承伤系数）
        - 魂印强度
        - 速度线先手/后手
        - v1.6.1：自身剩余血量、对手残血收尾价值、核心宠权重
        """
        if not self.loaded:
            self.load()
        if not pet:
            return 0.0
        opp_attr = self.attr_of(opp_species) if opp_species else ""
        my_attr = self.attr_of(pet.get("id") or 0)
        _r5s = self.ranked_skills(
            pet, opp_species,
            ctx={"allow_fifth": _pet_has_fifth(pet)})
        sid = _r5s[0][0] if _r5s else self.best_skill(pet, opp_species)
        mv = self.moves.get(int(sid or 0)) or {}
        pw = float(mv.get("power") or 0)
        acc = float(mv.get("accuracy") or 100)
        f_out = self.factor(mv.get("type_name") or my_attr, opp_attr) if opp_attr else 1.0
        f_in = self.factor(opp_attr, my_attr) if opp_attr else 1.0
        val = pw * (acc / 100.0) * max(0.3, f_out) * 0.55 + 45.0 / max(0.5, f_in)
        try:
            if self.kb is not None:
                val += self.effective_soul_score(pet.get("id") or 0) * 2.0
        except Exception:                          # noqa: BLE001
            pass
        # v1.5.2 对手威胁：预测具体技能 → 承伤/控制/回复/先制（Phase D 同时识别魂印免控）
        try:
            _tp = self.threat_profile(opp_species, pet) if opp_species else {}
            if _tp:
                _my_immune = False
                if self.kb is not None:
                    _mtr_s = self.soul_traits(pet.get("id") or 0) or {}
                    if _mtr_s.get("immune_abn"):
                        _my_immune = True
                    else:
                        for _sid in _pet_skill_ids(pet, allow_fifth=_pet_has_fifth(pet)):
                            _tg = self.skill_tags(_sid)
                            if any(t in _tg for t in ("免疫异常", "护盾", "解除异常",
                                                      "免伤", "减伤")):
                                _my_immune = True
                                break
                # 预测最大承伤：威力×克制越高，留场越危险
                val -= min(22.0, float(_tp.get("incoming") or 0) * 0.10)
                if _tp.get("control") and not _my_immune:
                    val -= 8.0
                elif _tp.get("control") and _my_immune:
                    val += 8.0
                if _tp.get("heal"):
                    val -= 4.0
                if _tp.get("priority"):
                    val -= 3.0
        except Exception:                          # noqa: BLE001
            pass
        edge = 0
        try:
            if speeds and opp_species:
                import speed_data as _SD
                spd = int((speeds or {}).get(int(pet.get("catchTime") or 0)) or 0)
                if spd:
                    edge = int(_SD.speed_edge(spd, int(opp_species))[0])
        except Exception:                          # noqa: BLE001
            edge = 0
        if edge > 0:
            val += 10.0
        elif edge < 0:
            val -= 5.0
        # v1.6.1 队伍联防：残血/残局权重
        try:
            _hp = max(0.0, min(1.0, float(hp_ratio)))
        except (TypeError, ValueError):
            _hp = 1.0
        val *= (0.55 + 0.45 * _hp)
        try:
            _ohp = max(0.0, min(1.0, float(opp_hp_ratio)))
        except (TypeError, ValueError):
            _ohp = 1.0
        if _ohp < 0.35:
            val += (0.35 - _ohp) * 20.0      # 对手残血：留场收尾价值更高
        if core:
            val += 6.0                        # 核心宠留场优先
        return float(val)

    def evaluate_switch(self, bench_pets, active_pet, opp_species=0,
                        speeds=None, exclude=(), switch_cost=8.0,
                        hp_map=None, core_ct=0, active_hp_ratio=1.0,
                        opp_hp_ratio=1.0, opp_switch_pred=None):
        """联防/换手 AI：比较“留场”和“换人”的综合评分。

        v1.6.1 团队联防：
        - hp_map: {catchTime: 血量比例}，场下残血宠换上来会扣分
        - core_ct: 核心宠 catchTime，换核心宠上场额外扣分（保护核心）
        - 对手残血时提高换宠成本（不轻易放弃收尾）
        - 自身残血时降低换宠成本（更积极求生）
        返回 {"stay", "best_ct", "best_score", "value", ...}
        value > 0 表示换人更优；>阈值时调用方真正换（保守）。
        """
        if not self.loaded:
            self.load()
        try:
            _act_hp = max(0.0, min(1.0, float(active_hp_ratio)))
        except (TypeError, ValueError):
            _act_hp = 1.0
        try:
            _opp_hp = max(0.0, min(1.0, float(opp_hp_ratio)))
        except (TypeError, ValueError):
            _opp_hp = 1.0
        _cost = float(switch_cost)
        if _opp_hp < 0.25:
            _cost += 6.0                   # 对手残血：别轻易把收尾机会换走
        if _act_hp < 0.30:
            _cost -= 2.0                   # 自己快死：换人更急
        __act_ct = 0
        try:
            __act_ct = int((active_pet or {}).get("catchTime") or 0)
        except (TypeError, ValueError):
            __act_ct = 0
        stay = self.stay_value(active_pet, opp_species, speeds,
                               hp_ratio=_act_hp,
                               core=bool(core_ct and __act_ct == core_ct),
                               opp_hp_ratio=_opp_hp)
        # v1.6.2 对手换宠预测：对手大概率换人时，留场压力下降
        _pp = 0.0
        _pt = []
        try:
            if isinstance(opp_switch_pred, dict):
                _pp = float(opp_switch_pred.get("prob") or 0)
                _pt = [int(x) for x in (opp_switch_pred.get("targets") or []) if x]
        except (TypeError, ValueError):
            _pp, _pt = 0.0, []
        if _pp >= 0.35:
            stay += _pp * 6.0
        excl = set(exclude or ())
        best_ct = 0
        best_score = -1e9
        for pet in (bench_pets or []):
            try:
                ct = int(pet.get("catchTime") or 0)
            except (TypeError, ValueError):
                continue
            if not ct or ct in excl:
                continue
            _hp = 1.0
            if isinstance(hp_map, dict):
                try:
                    _hp = max(0.0, min(1.0, float(hp_map.get(ct, 1.0))))
                except (TypeError, ValueError):
                    _hp = 1.0
            sc = self.stay_value(pet, opp_species, speeds, hp_ratio=_hp,
                                 core=bool(core_ct and ct == core_ct),
                                 opp_hp_ratio=_opp_hp) - _cost
            # AI Phase D 2-ply 前瞻：主动换宠上场必吃对手 1 击，若换上来濒死/吃大克制则重罚
            try:
                if opp_species:
                    _tp2 = self.threat_profile(opp_species, pet) or {}
                    _inc2 = float(_tp2.get("incoming") or 0.0)
                    _oa2 = self.attr_of(opp_species)
                    _pa2 = self.attr_of(pet.get("id") or 0)
                    _fin2 = self.factor(_oa2, _pa2) if (_oa2 and _pa2) else 1.0
                    _hit_ratio = min(1.0, max(_inc2, 150.0 * _fin2) / 360.0)
                    if _hit_ratio >= _hp * 0.85 or (_fin2 >= 1.5 and _hp < 0.65):
                        sc -= 38.0
            except Exception:                  # noqa: BLE001
                pass
            if core_ct and ct == core_ct:
                sc -= 8.0                  # 保护核心宠，别轻易送上去
            # v1.6.2 对手可能换到克制我们的宠 → 降低该换人目标分
            if _pp >= 0.35 and _pt:
                try:
                    _pa = self.attr_of(pet.get("id") or 0)
                    for _tx in _pt[:2]:
                        _tta = self.attr_of(_tx)
                        if _tta and _pa and self.factor(_tta, _pa) >= 1.5:
                            sc -= 10.0 * _pp
                            break
                except Exception:              # noqa: BLE001
                    pass
            if sc > best_score:
                best_score = sc
                best_ct = ct
        if not best_ct:
            return {"stay": round(stay, 1), "best_ct": 0,
                    "best_score": 0.0, "value": 0.0,
                    "switch_cost": round(_cost, 1)}
        return {"stay": round(stay, 1), "best_ct": best_ct,
                "best_score": round(best_score, 1),
                "value": round(best_score - stay, 1),
                "switch_cost": round(_cost, 1)}





def _pet_has_fifth(pet):
    """基于登录/开战初始化的 skill_levels(PP) 判定精灵是否已解锁且第 5 技能有 PP。"""
    if not isinstance(pet, dict):
        return False
    skills = [int(s) for s in (pet.get("skills") or []) if s]
    if len(skills) < 5:
        return False
    sl = pet.get("skill_levels") or []
    if len(sl) >= 5:
        try:
            return int(sl[4] or 0) > 0
        except (TypeError, ValueError):
            return False
    return False


def _pet_skill_ids(pet, allow_fifth=False):
    """宠物可用技能：默认排除第 5 格（未解锁时服务端判无效）；
    当服务端 2505 skillList 确认第 5 格 PP>0（allow_fifth=True）或 FLASH_ALLOW_FIFTH=1 时纳入。
    """
    skills = [int(s) for s in (pet.get("skills") or []) if s]
    if len(skills) >= 5 and not allow_fifth and os.environ.get("FLASH_ALLOW_FIFTH", "0") != "1":
        return skills[:4]
    return skills

def _safe_int(v, default=0):
    try:
        return int(float(v))
    except Exception:
        return default


# 单例
POLICY = BattlePolicy()


def get_policy():
    return POLICY.load()
