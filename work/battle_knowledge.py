# -*- coding: utf-8 -*-
"""魂印 / 技能效果知识库（v1.0.18）。

数据源：
  seer_cfg/json/skill_effect.ini  效果ID -> tagA/tagB/tagC/info（GBK）
  seer_cfg/json/moves.ini         [技能ID] SideEffect(效果ID列表)/AtkNum/MustHit/Priority
  seer_cfg/json/soul_index.json   魂印条款索引（name/soul_id/clause_no/text/lexical_tags）

用途：
  skill_bonus(skill_id, ctx) -> 技能附加价值（异常/回复/先制/吸血/护盾...）
  soul_score(pet_name)       -> 魂印强度分（复活/控制/免疫/增伤...）
"""
import json
import os

import client_paths as CP

_EFFECT_W = {
    "施加异常": 10.0, "附加伤害": 5.0, "增伤": 6.0, "恢复": 6.0, "先制": 8.0,
    "强化": 5.0, "消除回合": 5.0, "吸血": 5.0, "效果无效": 8.0, "消除强化": 5.0,
    "弱化": 4.0, "致命一击": 5.0, "减PP": 3.0, "吸强": 5.0, "减伤": 5.0,
    "免伤": 6.0, "护盾": 5.0, "免疫异常": 6.0, "闪避": 5.0, "解除弱化": 3.0,
    "免疫": 6.0,
}
_SOUL_TAG_W = {
    "复活／保命": 6.0, "行动／控制": 5.0, "资源／规则": 4.0,
    "场下／团队": 4.0, "状态／阈值": 1.0, "概率": 1.0,
}
_SOUL_KEY_W = (
    (("免疫", "无视", "抵挡", "不受"), 3.0),
    (("复活", "保留", "恢复", "回复", "满体力"), 3.0),
    (("增伤", "提升", "提高"), 2.0),
    (("降低", "减少", "削弱"), 2.0),
    (("先制", "优先"), 2.0),
    (("每回合",), 1.0),
)


_SOUL_CLAUSE_W = (
    # (关键词组, 分值, 说明)
    (("保留1点", "保留 1 点", "复活", "免死"), 6.0),
    (("免疫异常", "免疫所有异常", "免疫受到的异常"), 3.0),
    (("免疫", "无视", "不受", "抵挡"), 2.5),
    (("减少", "降低", "减伤"), 2.5),
    (("增伤", "伤害提升", "造成的伤害提高"), 2.5),
    (("疲惫", "害怕", "麻痹", "睡眠", "混乱", "石化", "冰封", "束缚", "封印", "失明", "沉默"), 3.0),
    (("恢复", "回复", "回复体力"), 2.0),
    (("先制",), 1.5),
    (("反弹", "反伤"), 3.0),
    (("每回合",), 1.0),
    (("首次登场", "登场时"), 1.0),
    (("己方", "下只出场", "场下"), 2.0),
    (("固定伤害", "百分比伤害", "真实伤害"), 1.5),
    (("技能无效", "属性技能无效", "攻击技能无效"), 3.0),
    (("PP值归零", "吸取对手所有技能", "减少对手所有技能"), 2.0),
    (("必定先手", "必定打出致命", "必定致命"), 2.0),
    (("驱逐", "无法主动切换"), 2.0),
    (("护盾",), 1.5),
)


def _read_gbk(path):
    try:
        with open(path, "rb") as stream:
            return stream.read().decode("gbk", "replace")
    except OSError:
        return ""


def _parse_ini(text):
    out = {}
    cur = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1].strip()
            out.setdefault(cur, {})
            continue
        if cur is not None and "=" in line:
            k, v = line.split("=", 1)
            out[cur][k.strip()] = v.strip()
    return out


def _find(name):
    for d in (CP.SEER_JSON, r"E:\seer研究室\seer_cfg\json"):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


class Knowledge:
    def __init__(self):
        self.effects = {}
        self.moves = {}
        self.souls = {}
        self.pet_souls = {}   # species_id(int) -> [魂印描述文本, ...]（petEffectIcons.ini）
        self.skin_to_base = {}  # skin/variant species_id(int) -> canonical base species_id(int)
        self._traits_cache = {}
        self.loaded = False

    def load(self):
        if self.loaded:
            return self
        p = _find("skill_effect.ini")
        if p:
            for eid, kv in _parse_ini(_read_gbk(p)).items():
                try:
                    self.effects[int(eid)] = {
                        "tagA": kv.get("tagA", ""),
                        "tagB": kv.get("tagB", ""),
                        "tagC": kv.get("tagC", ""),
                        "info": kv.get("info", ""),
                    }
                except ValueError:
                    continue
        p = _find("moves.ini")
        if p:
            for mid, kv in _parse_ini(_read_gbk(p)).items():
                try:
                    self.moves[int(mid)] = kv
                except ValueError:
                    continue
        # 完整魂印：petEffectIcons.ini（按精灵 id）+ effectIcon.ini（补齐 948 只现代精灵官方魂印）
        p = _find("petEffectIcons.ini")
        if p:
            for _eid, kv in _parse_ini(_read_gbk(p)).items():
                try:
                    _pid = int(kv.get("petid") or 0)
                except ValueError:
                    continue
                _desc = (kv.get("Desc") or "").replace("【换行】", "\n").strip()
                if _pid > 0 and _desc:
                    self.pet_souls.setdefault(_pid, []).append(_desc)
        p_ei = _find("effectIcon.ini")
        if p_ei:
            _ei_adv = {}
            _ei_norm = {}
            for _eid, kv in _parse_ini(_read_gbk(p_ei)).items():
                _txt = (kv.get("analyze") or kv.get("tips") or "").replace("|", "\n").strip()
                if not _txt:
                    continue
                _is_adv = str(kv.get("isAdv") or "0").strip() == "1"
                _dst = _ei_adv if _is_adv else _ei_norm
                for _tok in (kv.get("petId") or "").replace(",", " ").split():
                    if not _tok.isdigit():
                        continue
                    _pid = int(_tok)
                    if _pid <= 0 or _pid in self.pet_souls:
                        continue
                    _lst = _dst.setdefault(_pid, [])
                    if _txt not in _lst:
                        _lst.append(_txt)
            for _pid in set(_ei_adv) | set(_ei_norm):
                _chosen = _ei_adv.get(_pid) or _ei_norm.get(_pid) or []
                if _chosen:
                    # 合并为单段文本，避免多条目精灵在条款计分时重复累加
                    self.pet_souls[_pid] = ["\n".join(_chosen)]
        # 皮肤/变体 ID -> 本体 ID 映射（优先级：Monsters2.ini RealId > AllSkin.ini MonID > 同名回溯）
        p = _find("Monsters2.ini")
        _m_rows = _parse_ini(_read_gbk(p)) if p else {}
        if _m_rows:
            _by_name = {}
            for _mid, kv in _m_rows.items():
                try:
                    _mid_i = int(_mid)
                except ValueError:
                    continue
                try:
                    _real_i = int(kv.get("RealId") or 0)
                except ValueError:
                    _real_i = 0
                if _real_i > 0 and _mid_i != _real_i and _mid_i not in self.pet_souls:
                    self.skin_to_base[_mid_i] = _real_i
                _nm = (kv.get("DefName") or kv.get("Name") or "").strip()
                if _nm:
                    _by_name.setdefault(_nm, []).append(_mid_i)
        p = _find("AllSkin.ini")
        if p:
            for _sk_idx, kv in _parse_ini(_read_gbk(p)).items():
                try:
                    _idx_i = int(_sk_idx)
                    _mon_i = int(kv.get("MonID") or 0)
                except ValueError:
                    continue
                _sk_id = 1400000 + _idx_i
                if _idx_i > 0 and _mon_i > 0 and _sk_id not in self.skin_to_base:
                    self.skin_to_base[_sk_id] = _mon_i
        if _m_rows:
            for _pids in _by_name.values():
                if len(_pids) < 2:
                    continue
                _bases = [x for x in sorted(_pids) if x in self.pet_souls]
                if not _bases:
                    continue
                _canon = _bases[0]
                for _x in _pids:
                    if _x not in self.pet_souls and _x not in self.skin_to_base:
                        self.skin_to_base[_x] = _canon
        p = _find("soul_index.json")
        if not p:
            cand = r"E:\seer研究室\全部脚本与对战记录\seer实验室\output\PVP强度表V3_20261018\剩余534魂印条款索引.json"
            if os.path.isfile(cand):
                p = cand
        if p:
            try:
                with open(p, encoding="utf-8") as stream:
                    data = json.load(stream)
                for rec in data or []:
                    nm = (rec.get("name") or "").strip()
                    if nm:
                        self.souls.setdefault(nm, []).append(rec)
            except (OSError, ValueError):
                pass
        self.loaded = True
        return self

    # ---------- 技能 ----------
    def skill_effect_ids(self, skill_id):
        self.load()
        kv = self.moves.get(int(skill_id or 0)) or {}
        out = []
        for tok in (kv.get("SideEffect") or "").replace(",", " ").split():
            try:
                out.append(int(tok))
            except ValueError:
                continue
        return out

    def skill_tags(self, skill_id):
        self.load()
        tags = {}
        for eid in self.skill_effect_ids(skill_id):
            t = (self.effects.get(eid) or {}).get("tagA") or ""
            if t:
                tags[t] = tags.get(t, 0) + 1
        return tags

    def skill_texts(self, skill_id):
        self.load()
        return [(self.effects.get(eid) or {}).get("info", "")
                for eid in self.skill_effect_ids(skill_id)]

    def skill_bonus(self, skill_id, ctx=None):
        """技能附加价值分（异常/恢复/先制/吸血…），可按战斗上下文加权。"""
        self.load()
        tags = self.skill_tags(skill_id)
        if not tags:
            return 0.0
        ctx = ctx or {}
        my_low = float(ctx.get("my_hp_ratio") or 1.0) < 0.35
        opp_low = float(ctx.get("opp_hp_ratio") or 1.0) < 0.30
        opp_soul = float(ctx.get("opp_soul") or 0.0) >= 6.0
        total = 0.0
        for tag, cnt in tags.items():
            w = _EFFECT_W.get(tag, 2.0) * cnt
            if my_low and tag in ("恢复", "吸血", "减伤", "免伤", "护盾", "免疫异常"):
                w *= 2.0
            if opp_low and tag in ("附加伤害", "增伤", "先制", "致命一击"):
                w *= 1.4
            if opp_soul and tag in ("施加异常", "效果无效"):
                w *= 1.4
            total += w
        return min(45.0, total)

    # ---------- 魂印 ----------
    def soul_records(self, pet_name):
        self.load()
        return self.souls.get((pet_name or "").strip(), [])

    _TRAIT_KEYS = {
        "revive": ("保留1点", "保留 1 点", "复活", "免死"),
        "immune_abn": ("免疫异常", "免疫所有异常", "免疫异常状态", "免疫受到的异常"),
        "immune_dmg": ("免疫伤害", "免疫受到的伤害", "不受伤害"),
        "reduce": ("减少", "减伤", "降低受到的"),
        "control": ("疲惫", "害怕", "麻痹", "睡眠", "混乱", "石化", "冰封", "束缚", "封印"),
        "heal": ("恢复体力", "回复体力", "恢复自身"),
        "boost": ("强化", "提升", "提高"),
        "priority": ("先制",),
    }

    def resolve_species_id(self, species_id):
        """将皮肤/变体 ID（如 1400565、15500）回溯到带魂印的本体 ID。"""
        self.load()
        _sp = int(species_id or 0)
        if _sp in self.pet_souls:
            return _sp
        return self.skin_to_base.get(_sp, _sp)

    def soul_traits(self, species_id):
        """解析精灵魂印特征（用于针对性出招）。"""
        self.load()
        _sp = self.resolve_species_id(species_id)
        if _sp in self._traits_cache:
            return self._traits_cache[_sp]
        texts = self.pet_souls.get(_sp) or []
        traits = {k: False for k in self._TRAIT_KEYS}
        if texts:
            joined = "\n".join(texts)
            for k, kws in self._TRAIT_KEYS.items():
                traits[k] = any(w in joined for w in kws)
        self._traits_cache[_sp] = traits
        return traits

    def soul_traits_by_name(self, pet_name):
        """按名称从 534 条索引回退解析魂印特征。"""
        recs = self.soul_records(pet_name)
        traits = {k: False for k in self._TRAIT_KEYS}
        if recs:
            joined = "\n".join((r.get("text") or "") for r in recs)
            for k, kws in self._TRAIT_KEYS.items():
                traits[k] = any(w in joined for w in kws)
        return traits

    def soul_score_by_species(self, species_id):
        """按精灵 id 从 petEffectIcons+effectIcon 描述评分（去重合并防多条目双倍虚高）。"""
        self.load()
        _sp = self.resolve_species_id(species_id)
        texts = self.pet_souls.get(_sp) or []
        if not texts:
            return self.soul_score("")
        joined = "\n".join(texts)
        score = 0.0
        for kws, w in _SOUL_CLAUSE_W:
            if any(k in joined for k in kws):
                score += w
        # 现代多机制长魂印（如圣灵谱尼/镇世/混元天尊）给予适度丰富度加权
        score += min(3.0, len(joined) / 300.0)
        return min(26.0, round(score, 2))

    def infer_traits_from_skills(self, skill_ids):
        """当精灵缺少魂印描述时，根据 moves.ini / skill_effect.ini 推断核心战术画像。"""
        self.load()
        traits = {k: False for k in self._TRAIT_KEYS}
        if not skill_ids:
            return traits
        tag_hits = set()
        for sid in skill_ids:
            try:
                _si = int(sid or 0)
            except (TypeError, ValueError):
                continue
            if _si <= 0:
                continue
            mv = self.moves.get(_si) or {}
            try:
                _pri = int(mv.get("Priority") or 0)
                if _pri > 2147483647:
                    _pri -= 4294967296
                elif _pri > 32767:
                    _pri -= 65536
                if _pri > 0:
                    traits["priority"] = True
            except (TypeError, ValueError):
                pass
            tag_hits.update(self.skill_tags(_si).keys())
        if "免疫异常" in tag_hits:
            traits["immune_abn"] = True
        if "免伤" in tag_hits or "护盾" in tag_hits:
            traits["immune_dmg"] = True
        if "减伤" in tag_hits:
            traits["reduce"] = True
        if "施加异常" in tag_hits:
            traits["control"] = True
        if "恢复" in tag_hits or "吸血" in tag_hits:
            traits["heal"] = True
        if "强化" in tag_hits or "增伤" in tag_hits:
            traits["boost"] = True
        if "先制" in tag_hits:
            traits["priority"] = True
        return traits

    def infer_score_from_skills(self, skill_ids):
        """无魂印条目时基于技能池机制丰富度给出保守折算分（上限 10.0，不覆盖强魂印）。"""
        traits = self.infer_traits_from_skills(skill_ids)
        wmap = {
            "immune_abn": 2.2, "immune_dmg": 2.0, "control": 2.0,
            "heal": 1.6, "reduce": 1.4, "boost": 1.2, "priority": 1.0,
        }
        sc = sum(w for k, w in wmap.items() if traits.get(k))
        return min(10.0, round(sc, 2))

    def soul_score(self, pet_name):
        recs = self.soul_records(pet_name)
        if not recs:
            return 0.0
        score = 0.0
        for rec in recs:
            for t in rec.get("lexical_tags") or []:
                score += _SOUL_TAG_W.get(t, 0.0)
            text = rec.get("text") or ""
            for kws, w in _SOUL_KEY_W:
                if any(k in text for k in kws):
                    score += w
            for kws, w in _SOUL_CLAUSE_W:
                if any(k in text for k in kws):
                    score += w
        return min(18.0, score)


_KB = None


def get_knowledge():
    global _KB
    if _KB is None:
        _KB = Knowledge().load()
    return _KB
