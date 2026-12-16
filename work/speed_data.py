# -*- coding: utf-8 -*-
"""速度线基础：基础速度表 + 我方宠物实际速度解析 + 对局速度观测。

三部分：
1. 基础速度表：解析 seer_cfg/json/Monsters2.ini（id → 名称/属性/体力/物攻/…/速度）
2. 我方实际速度：从 1001 init body 的宠物记录解析（等级/天赋/EV 后的真实速度）
   记录格式（大端）：id(u32) name(16B) generation(u32) 14×u32(dv..speed) 6×u32(ev)
   其中速度 = 第 14 个字段（vals[13]），物攻/物防/特攻/特防 = vals[9..12]
3. 对局速度缓存：根据 2505 出手顺序（first/second）+ 双方优先级相同，
   记录“我方速度 >= 对手”或“<= 对手”的约束，累积出每个物种的速度区间。

用法：
    import speed_data as SD
    SD.load_base()
    stats = SD.parse_my_stats(init_body, pets)      # {catchTime: {...speed}}
    SD.record_battle_order(d5, my_uid, stats, opp_species)   # 记录一次观测
    SD.bounds(species_id)                            # (lo, hi)
    SD.likely_faster(my_speed, species_id)           # True/False/None
"""
import json
import os
import re

import client_paths as CP

_BASE = None
_OBS = None
_OBS_DIRTY = 0

_EST_DV = 31


def _seer_json_dir():
    for p in (getattr(CP, "SEER_JSON", ""),
              os.path.join(getattr(CP, "DATA", ""), "seer_cfg", "json"),
              os.path.join(getattr(CP, "RES", ""), "data", "seer_cfg", "json")):
        if p and os.path.isfile(os.path.join(str(p), "Monsters2.ini")):
            return str(p)
    return ""


def _parse_ini_blocks(path):
    out = {}
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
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
            if cur is not None:
                out[cur] = buf
            cur = line[1:-1]
            buf = {}
        elif "=" in line and cur is not None:
            k, _, v = line.partition("=")
            buf[k.strip()] = v.strip()
    if cur is not None:
        out[cur] = buf
    return out


def _num(v, default=0):
    try:
        return int(str(v).strip() or default)
    except (TypeError, ValueError):
        return default


_SKIN_MAP = None


def load_base():
    """加载基础速度表：{species_id: {name,type,hp,atk,def,spatk,spdef,speed}}。"""
    global _BASE, _SKIN_MAP
    if _BASE is not None:
        return _BASE
    d = _seer_json_dir()
    raw = _parse_ini_blocks(os.path.join(d, "Monsters2.ini")) if d else {}
    base = {}
    skin_map = {}
    by_name = {}
    for sid, f in raw.items():
        try:
            k = int(sid)
        except ValueError:
            continue
        nm = (f.get("DefName") or f.get("Name") or "").strip()
        sp = _num(f.get("速度"))
        real_id = _num(f.get("RealId"))
        base[k] = {
            "name": nm,
            "type": _num(f.get("Type")),
            "hp": _num(f.get("体力")),
            "atk": _num(f.get("物攻")),
            "def": _num(f.get("物防")),
            "spatk": _num(f.get("特攻")),
            "spdef": _num(f.get("特防")),
            "speed": sp,
            "real_id": real_id,
        }
        if real_id > 0 and real_id != k and sp <= 0:
            skin_map[k] = real_id
        if nm:
            by_name.setdefault(nm, []).append(k)
    if d:
        allskin = _parse_ini_blocks(os.path.join(d, "AllSkin.ini"))
        for sk_idx, kv in allskin.items():
            try:
                idx_i = int(sk_idx)
                mon_i = int(kv.get("MonID") or 0)
            except ValueError:
                continue
            sk_id = 1400000 + idx_i
            if idx_i > 0 and mon_i > 0 and sk_id not in skin_map:
                skin_map[sk_id] = mon_i
    for pids in by_name.values():
        if len(pids) < 2:
            continue
        with_spd = [x for x in sorted(pids) if (base.get(x) or {}).get("speed", 0) > 0]
        if not with_spd:
            continue
        canon = with_spd[0]
        for x in pids:
            if (base.get(x) or {}).get("speed", 0) <= 0 and x not in skin_map:
                skin_map[x] = canon
    _BASE = base
    _SKIN_MAP = skin_map
    return base


def resolve_species_id(species_id):
    """将皮肤/变体 ID 回溯到有基础速度的本体 ID。"""
    load_base()
    try:
        sid = int(species_id or 0)
    except (TypeError, ValueError):
        return 0
    if sid <= 0:
        return 0
    rec = (_BASE or {}).get(sid)
    if rec and int(rec.get("speed") or 0) > 0:
        return sid
    return (_SKIN_MAP or {}).get(sid, sid)


def base_speed(species_id):
    sid = resolve_species_id(species_id)
    b = load_base().get(sid)
    return int(b.get("speed") or 0) if b else 0


def species_name(species_id):
    b = load_base().get(int(species_id or 0))
    if b and b.get("name"):
        return b["name"]
    b2 = load_base().get(resolve_species_id(species_id))
    return (b2 or {}).get("name") or ""


def speed_range(species_id, level=100):
    """对手速度估算区间（未知性格/EV）：[min, max]。"""
    b = load_base().get(resolve_species_id(species_id))
    if not b:
        return (0, 0)
    base = int(b.get("speed") or 0)
    lv = max(1, min(100, int(level or 100)))
    # 速度 = (base*2 + dv + ev/4) * lv/100 + 5，再乘性格(0.9/1.0/1.1)
    def _calc(ev, dv, nat):
        return int(((base * 2 + dv + ev // 4) * lv / 100.0 + 5) * nat)
    return (_calc(0, 0, 0.9), _calc(252, _EST_DV, 1.1))


# ---------------------------------------------------------------- 我方实际速度
def parse_my_stats(init_body, pets):
    """从 init body 解析我方宠物真实属性（速度/攻防等）。

    pets: pets_from_init.parse_pet_segments 的结果（需包含 start/id/catchTime）
    返回 {catchTime: {"id","level","speed","atk","def","spatk","spdef","hp"}}
    """
    out = {}
    if not init_body:
        return out
    for p in (pets or []):
        try:
            start = int(p.get("start") or 0)
            ct = int(p.get("catchTime") or 0)
            if not start or not ct:
                continue
            off = start
            sid = int.from_bytes(init_body[off:off + 4], "big")
            off += 4 + 16          # id + name(16B)
            off += 4               # generation
            vals = []
            for _ in range(14):
                vals.append(int.from_bytes(init_body[off:off + 4], "big"))
                off += 4
            evs = []
            for _ in range(6):
                evs.append(int.from_bytes(init_body[off:off + 4], "big"))
                off += 4
            out[ct] = {
                "id": int(p.get("id") or sid or 0),
                "level": int(p.get("level") or 100),
                "speed": vals[13],
                "atk": vals[9],
                "def": vals[10],
                "spatk": vals[11],
                "spdef": vals[12],
                "hp": vals[8] or vals[7],
                "dv": vals[0],
                "nature": vals[1],
                "ev_speed": evs[5] if len(evs) > 5 else 0,
            }
        except Exception:              # noqa: BLE001
            continue
    return out


# ---------------------------------------------------------------- 对手速度观测
def _obs_path():
    try:
        return os.path.join(str(CP.WORK), "battle_cache.json")
    except Exception:                  # noqa: BLE001
        return ""


def load_obs():
    global _OBS
    if _OBS is not None:
        return _OBS
    _OBS = {}
    path = _obs_path()
    if path and os.path.isfile(path):
        try:
            d = json.load(open(path, encoding="utf-8"))
            if isinstance(d, dict):
                _OBS = d
        except Exception:              # noqa: BLE001
            _OBS = {}
    return _OBS


def save_obs(force=False):
    global _OBS_DIRTY
    if not force and _OBS_DIRTY < 5:
        return
    path = _obs_path()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(_OBS or {}, fh, ensure_ascii=False, indent=1)
        _OBS_DIRTY = 0
    except Exception:                  # noqa: BLE001
        pass


_MAX_SAMPLES = 400          # 每物种最多保留的原始观测样本
_MAX_SPEED_FOR_SAMPLE = 4000


def observe(our_speed, opp_species, faster):
    """记录一次速度观测。

    同时保留：
    - 旧区间字段 lo/hi（兼容后台/知识库页面）
    - v1.4.8 原始样本 samples: [[我方速度, 1=我方先手 / 0=对手先手], ...]
      样本按“对手配置”天然混合（不同性格/学习力/刻印），比区间求交更稳。
    """
    global _OBS_DIRTY
    try:
        our_speed = int(our_speed)
        opp_species = int(opp_species)
    except (TypeError, ValueError):
        return
    if our_speed <= 0 or opp_species <= 0:
        return
    if our_speed > _MAX_SPEED_FOR_SAMPLE:
        return
    obs = load_obs()
    key = str(opp_species)
    rec = obs.setdefault(key, {"lo": None, "hi": None, "n": 0, "samples": []})
    if faster:
        hi = rec.get("hi")
        rec["hi"] = our_speed if hi is None else min(int(hi), our_speed)
    else:
        lo = rec.get("lo")
        rec["lo"] = our_speed if lo is None else max(int(lo), our_speed)
    rec["n"] = int(rec.get("n") or 0) + 1
    samples = rec.get("samples")
    if not isinstance(samples, list):
        samples = []
    samples.append([our_speed, 1 if faster else 0])
    if len(samples) > _MAX_SAMPLES:
        samples = samples[-_MAX_SAMPLES:]
    rec["samples"] = samples
    _OBS_DIRTY += 1
    save_obs()


def bounds(species_id):
    """返回已观测到的速度区间 (lo, hi)，None 表示未知（兼容旧接口）。"""
    sid = resolve_species_id(species_id)
    obs = load_obs().get(str(sid))
    if not obs:
        return (None, None)
    return (obs.get("lo"), obs.get("hi"))


def speed_edge(my_speed, species_id):
    """根据原始样本判断先手优势。

    返回 (edge, detail)：
      edge = 1  比较稳先手；-1 比较稳后手；0 不确定
      detail = {"faster_votes":n, "slower_votes":n, "ratio":r}
    判定规则（保守，避免被单一配置误导）：
      - 我方曾以速度 s 先手（对手速度 < s）：若 s <= 当前速度 → 当前也先手，投票 faster
      - 我方曾以速度 s 后手（对手速度 > s）：若 s >= 当前速度 → 当前也后手，投票 slower
      - 需要 >=2 票且同向占比 >=75% 才给结论；否则返回 0
    """
    try:
        my_speed = int(my_speed)
        sid = resolve_species_id(species_id)
    except (TypeError, ValueError):
        return (0, {})
    if my_speed <= 0 or sid <= 0:
        return (0, {})
    obs = load_obs().get(str(sid)) or {}
    samples = obs.get("samples")
    if not isinstance(samples, list):
        samples = []
    yes = no = 0
    for s in samples:
        try:
            si = int(s[0])
            fi = int(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        if fi and si <= my_speed:
            yes += 1
        elif (not fi) and si >= my_speed:
            no += 1
    total = yes + no
    if total >= 2:
        ratio = yes / float(total)
        if ratio >= 0.75:
            return (1, {"faster_votes": yes, "slower_votes": no, "ratio": ratio})
        if ratio <= 0.25:
            return (-1, {"faster_votes": yes, "slower_votes": no, "ratio": ratio})
        return (0, {"faster_votes": yes, "slower_votes": no, "ratio": ratio})
    # 样本不足时退回旧区间 + 基础速度估算
    lo, hi = bounds(sid)
    if hi is not None and my_speed > int(hi):
        return (1, {"faster_votes": yes, "slower_votes": no, "ratio": 1.0})
    if lo is not None and my_speed < int(lo):
        return (-1, {"faster_votes": yes, "slower_votes": no, "ratio": 0.0})
    if lo is not None and hi is not None:
        return ((1 if my_speed >= (int(lo) + int(hi)) / 2.0 else -1),
                {"faster_votes": yes, "slower_votes": no, "ratio": 0.5})
    est_lo, est_hi = speed_range(sid)
    if est_hi and my_speed > est_hi:
        return (1, {"faster_votes": yes, "slower_votes": no, "ratio": 1.0})
    if est_lo and my_speed < est_lo:
        return (-1, {"faster_votes": yes, "slower_votes": no, "ratio": 0.0})
    return (0, {"faster_votes": yes, "slower_votes": no, "ratio": 0.0})


def likely_faster(my_speed, species_id):
    """我方速度是否大概率快于该物种（返回 True/False/None）。"""
    edge, _detail = speed_edge(my_speed, species_id)
    if edge > 0:
        return True
    if edge < 0:
        return False
    return None


def record_battle_order(d5, my_uid, my_stats, opp_species_map, moves=None):
    """从 2505 解码结果记录一次出手顺序（调用方保证 d5 有效）。

    d5: seerproto.battle.decode_use_skill_info 的返回值
    my_uid: 当前账号 uid
    my_stats: {catchTime: {speed:...}}
    opp_species_map: {catchTime: species_id}
    moves: 可选 {skill_id: {priority:...}} 静态技能表（AI Phase D：防先制+3 技能污染速度线）
    返回观测记录或 None。
    """
    try:
        segs = d5.get("segments") or []
        if len(segs) < 2:
            return None
        mine = None
        theirs = None
        for idx, seg in enumerate(segs[:2]):
            try:
                uid = int(seg.get("userID") or 0)
            except (TypeError, ValueError):
                uid = 0
            if uid == int(my_uid or 0):
                mine = (idx, seg)
            else:
                theirs = (idx, seg)
        if not mine or not theirs:
            return None
        my_idx, my_seg = mine
        op_idx, op_seg = theirs
        try:
            my_prio = int(my_seg.get("priority") or 0)
            op_prio = int(op_seg.get("priority") or 0)
        except (TypeError, ValueError):
            return None
        if my_prio != op_prio:
            return None          # 出手顺序由先制差决定，不能推断速度
        my_ct = int(my_seg.get("petcatchtime") or 0)
        op_ct = int(op_seg.get("petcatchtime") or 0)
        my_sk = int(my_seg.get("skillID") or 0)
        op_sk = int(op_seg.get("skillID") or 0)
        if not my_ct or not op_ct or not my_sk or not op_sk:
            return None
        # AI Phase D: 2505 的 priority 字段有时全为 0，必须同时核对静态技能先制
        if isinstance(moves, dict) and moves:
            _my_mv = moves.get(my_sk)
            _op_mv = moves.get(op_sk)
            if _my_mv is not None and _op_mv is not None:
                _mp = int(_my_mv.get("priority") or 0)
                _op = int(_op_mv.get("priority") or 0)
                if _mp != _op:
                    return None
        faster = (my_idx < op_idx)
        my_speed = int(((my_stats or {}).get(my_ct) or {}).get("speed") or 0)
        opp_sp_raw = int((opp_species_map or {}).get(op_ct) or 0)
        opp_sp = resolve_species_id(opp_sp_raw) if opp_sp_raw else 0
        # AI Phase D: 双方能力等级(battleLv)不等时不写入全局基础速度样本，避免加速强化污染 speed_obs.json
        _my_blv = int(my_seg.get("battleLv") or 0)
        _op_blv = int(op_seg.get("battleLv") or 0)
        _buffed = (_my_blv != _op_blv)
        if my_speed and opp_sp and not _buffed:
            observe(my_speed, opp_sp, faster)
        return {"faster": faster, "live_edge": 1 if faster else -1,
                "my_speed": my_speed, "opp_species": opp_sp,
                "my_ct": my_ct, "opp_ct": op_ct, "buffed": _buffed}
    except Exception:                  # noqa: BLE001
        return None


def summary(limit=20):
    """速度观测摘要（后台/调试用）。"""
    obs = load_obs()
    out = []
    for sp, rec in obs.items():
        try:
            sid = int(sp)
        except ValueError:
            continue
        lo, hi = rec.get("lo"), rec.get("hi")
        out.append({"species": sid, "name": species_name(sid),
                    "lo": lo, "hi": hi, "n": rec.get("n") or 0,
                    "base": base_speed(sid)})
    out.sort(key=lambda x: -int(x.get("n") or 0))
    return out[:limit]


if __name__ == "__main__":
    load_base()
    print("基础速度表:", len(_BASE or {}), "个物种")
    print("示例 4677:", _BASE.get(4677), "| 估算区间:", speed_range(4677))
