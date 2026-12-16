# -*- coding: utf-8 -*-
"""管理后台 · 账号画像。

从解析后的对局数据（battles，含 turns）中提取每个账号的：
- 常用阵容（BP 出战 3/6 只）与胜率
- 常用精灵、首发次数、每只精灵的常用技能、观察到的 HP 上限
- 技能使用分布、属性/攻击技能比例、换宠频率、平均回合/耗时、活跃时段
- 对手常用精灵与对位胜率
只依赖 admin_server 传入的 sp_label / skill_meta / pct 回调，保持独立可测试。
"""
import html
import urllib.parse
from collections import Counter


def _n3(b):
    return 3 if str(b.get("mode") or "") == "3v3" else 6


def _hp_max(val):
    try:
        s = str(val or "")
        if "/" in s:
            return int(s.split("/", 1)[1])
    except Exception:                      # noqa: BLE001
        pass
    return 0


def build_profiles(data, skill_meta=None):
    """返回 {uid: profile}；profile 内所有聚合均为纯 Python 结构。"""
    battles = data.get("battles") or []
    prof = {}
    for b in battles:
        uid = str(b.get("uid") or "")
        if not uid or uid == "0":
            continue
        p = prof.get(uid)
        if p is None:
            p = {"uid": uid, "games": 0, "wins": 0, "modes": Counter(),
                 "rounds": [], "durs": [], "versions": Counter(),
                 "lineups": {}, "pets": {}, "skills": Counter(),
                 "atk": 0, "attr": 0, "other": 0,
                 "switch": 0, "turns": 0, "hours": Counter(),
                 "opps": Counter(), "opp_wins": Counter(),
                 "recent": []}
            prof[uid] = p
        won = 1 if b.get("won") else 0
        p["games"] += 1
        p["wins"] += won
        p["modes"][str(b.get("mode") or "?")] += 1
        p["versions"][str(b.get("version") or "?")] += 1
        try:
            if b.get("rounds") is not None:
                p["rounds"].append(int(b.get("rounds") or 0))
            if b.get("dur") is not None:
                p["durs"].append(float(b.get("dur") or 0))
        except Exception:                  # noqa: BLE001
            pass
        ts = str(b.get("ts") or "")
        if len(ts) >= 13:
            p["hours"][ts[11:13]] += 1

        # 我方出战（BP/服务器真实阵容）；旧日志可能缺失，退回 turns 里出现过精灵
        n_my = _n3(b)
        sp = []
        for x in (b.get("my_species") or []):
            try:
                sp.append(int(x))
            except Exception:              # noqa: BLE001
                pass
        lineup = tuple(sp[:n_my]) if len(sp) >= n_my else tuple(sp)
        if lineup:
            it = p["lineups"].setdefault(lineup, {"n": 0, "w": 0})
            it["n"] += 1
            it["w"] += won

        turns = b.get("turns") or []
        seen = set()
        first_pet = 0
        for t in turns:
            if not isinstance(t, dict):
                continue
            pet = t.get("my_sp")
            try:
                pet = int(pet) if pet is not None else 0
            except Exception:              # noqa: BLE001
                pet = 0
            if not pet:
                continue
            seen.add(pet)
            if not first_pet:
                first_pet = pet
            pe = p["pets"].setdefault(pet, {"n": 0, "w": 0, "first": 0,
                                            "skills": Counter(), "maxhp": 0})
            try:
                pe["maxhp"] = max(pe["maxhp"], _hp_max(t.get("my_hp")))
            except Exception:              # noqa: BLE001
                pass
            sk = t.get("sk")
            try:
                ski = int(str(sk), 16) if sk and str(sk).lower() not in ("0", "0000") else 0
            except Exception:              # noqa: BLE001
                ski = 0
            if ski:
                pe["skills"][ski] += 1
                p["skills"][ski] += 1
        # 每场按“精灵是否出战”记一次出场/胜场（避免同宠多回合重复计数）
        use_pets = set(lineup) if lineup else set(seen)
        for pet in use_pets:
            pe = p["pets"].setdefault(pet, {"n": 0, "w": 0, "first": 0,
                                            "skills": Counter(), "maxhp": 0})
            pe["n"] += 1
            pe["w"] += won
        if first_pet:
            pe = p["pets"].setdefault(first_pet, {"n": 0, "w": 0, "first": 0,
                                                  "skills": Counter(), "maxhp": 0})
            pe["first"] += 1

        # 行为：换宠次数、技能类别、对手
        prev = 0
        for t in turns:
            if not isinstance(t, dict):
                continue
            ct = t.get("my")
            if ct:
                if prev and ct != prev:
                    p["switch"] += 1
                prev = ct
            p["turns"] += 1
            sk = t.get("sk")
            try:
                ski2 = (int(str(sk), 16)
                        if sk and str(sk).lower() not in ("0", "0000") else 0)
            except Exception:              # noqa: BLE001
                ski2 = 0
            if ski2:
                cat = str((skill_meta or {}).get(ski2, {}).get("category_name") or "")
                if cat == "属性":
                    p["attr"] += 1
                elif cat in ("物理", "特殊"):
                    p["atk"] += 1
                else:
                    p["other"] += 1
            osp = t.get("opp_sp")
            try:
                osp = int(osp) if osp is not None else 0
            except Exception:              # noqa: BLE001
                osp = 0
            if osp:
                p["opps"][osp] += 1
                if won:
                    p["opp_wins"][osp] += 1
        if not turns:
            for x in (b.get("opp_species") or [])[:n_my]:
                try:
                    osp = int(x)
                except Exception:          # noqa: BLE001
                    continue
                p["opps"][osp] += 1
                if won:
                    p["opp_wins"][osp] += 1

        p["recent"].append({"ts": ts, "mode": b.get("mode") or "-",
                            "rounds": b.get("rounds") or 0,
                            "dur": b.get("dur") or 0,
                            "result": b.get("result") or "-",
                            "won": bool(won), "reason": b.get("reason")})
    for p in prof.values():
        p["recent"].sort(key=lambda x: x.get("ts") or "", reverse=True)
        p["recent"] = p["recent"][:30]
    return prof


def _skill_name(ski, skill_meta):
    v = skill_meta.get(int(ski)) or {}
    nm = str(v.get("name") or "")
    cat = str(v.get("category_name") or "")
    return ("%04X·%s" % (int(ski), nm)) if nm else ("%04X" % int(ski)), cat


def _top_skills(cnt, skill_meta, n=3):
    out = []
    for ski, c in cnt.most_common(n):
        nm, cat = _skill_name(ski, skill_meta)
        out.append("%s×%d%s" % (nm, c, ("〔%s〕" % cat) if cat else ""))
    return "、".join(out) or "-"


def _style(p):
    turns = p.get("turns") or 0
    atk = p.get("atk") or 0
    attr = p.get("attr") or 0
    games = p.get("games") or 1
    if not turns:
        return "无回合数据"
    other = max(0, turns - atk - attr)
    return ("属性技 %d%% · 攻击技 %d%% · 其他/无技能 %d%% · 换宠 %.1f 次/场"
            % (round(100.0 * attr / turns), round(100.0 * atk / turns),
               round(100.0 * other / turns),
               (p.get("switch") or 0) / float(games)))


def _sig(sp_label, sp_list):
    return "、".join(sp_label(x) for x in sp_list) or "-"


def profiles_body(data, sp_label, skill_meta, pct):
    prof = build_profiles(data, skill_meta)
    items = sorted(prof.items(), key=lambda kv: (-kv[1]["games"], kv[0]))
    rows = []
    for uid, p in items:
        games = p["games"]
        wins = p["wins"]
        pets = sorted(p["pets"].items(),
                      key=lambda kv: (-kv[1]["n"], -kv[1]["w"]))[:4]
        pet_txt = "、".join(sp_label(sp) for sp, _ in pets) or "-"
        lineup = None
        if p["lineups"]:
            lk = max(p["lineups"].items(), key=lambda kv: kv[1]["n"])[0]
            lineup = _sig(sp_label, lk)
        last = p["recent"][0]["ts"] if p["recent"] else "-"
        rows.append(
            "<tr><td><a href='/profile?uid=%s'>%s</a></td>"
            "<td>%s</td><td>%d</td><td class='ok'>%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                urllib.parse.quote(uid), html.escape(uid),
                html.escape(",".join("%s×%d" % (k, v) for k, v in
                                     p["modes"].most_common())[:48]),
                games, pct(wins, games),
                html.escape(pet_txt), html.escape(lineup or "-"),
                html.escape(_style(p)), html.escape(last)))
    table = "".join(rows) or ("<tr><td colspan='8' class='hint'>"
                              "暂无带回合数据的对局；需要客户端 v1.3.6+ 上传日志</td></tr>")
    covered = sum(1 for _, p in items if p["turns"])
    body = ("""<h3>账号画像</h3>
<div class="hint">依据客户端上传的每局对战（BP 阵容 + 回合出招）自动聚合。
覆盖账号 <b>%d</b> 个；其中有回合数据的 <b>%d</b> 个。
旧版本日志可能只有胜负、没有阵容/回合。</div>
<table><tr><th>UID</th><th>模式</th><th>对局</th><th>胜率</th>
<th>核心精灵（按出场）</th><th>常用阵容</th><th>打法特征</th><th>最近活跃</th></tr>
%s</table>""" % (len(items), covered, table))
    return body


def profile_body(data, q, sp_label, skill_meta, pct):
    uid = (q.get("uid") or [""])[0].strip()
    prof = build_profiles(data, skill_meta)
    p = prof.get(uid)
    acc = (data.get("accounts") or {}).get(uid) or {}
    if not p:
        body = ("<h3>暂无账号 %s 的对局画像</h3>"
                "<div class='hint'>该账号还没有上传过带对局数据的日志。</div>"
                "<a class='btn2' href='/accounts'>返回账号列表</a>" % html.escape(uid))
        return body
    games = p["games"]
    wins = p["wins"]
    # 阵容
    line_rows = []
    for lk, v in sorted(p["lineups"].items(), key=lambda kv: -kv[1]["n"])[:8]:
        line_rows.append("<tr><td>%s</td><td>%d</td><td>%d</td><td class='ok'>%s</td></tr>"
                         % (html.escape(_sig(sp_label, lk)), v["n"], v["w"],
                            pct(v["w"], v["n"])))
    line_html = "".join(line_rows) or "<tr><td colspan='4' class='hint'>无阵容数据</td></tr>"
    # 精灵
    pet_rows = []
    for sp, d in sorted(p["pets"].items(), key=lambda kv: (-kv[1]["n"], -kv[1]["w"]))[:15]:
        pet_rows.append("<tr><td>%s</td><td>%d</td><td>%d</td><td class='ok'>%s</td>"
                        "<td>%d</td><td>%s</td><td>%s</td></tr>" % (
                            html.escape(sp_label(sp)), d["n"], d["w"],
                            pct(d["w"], d["n"]), d["first"],
                            html.escape(_top_skills(d["skills"], skill_meta, 3)),
                            ("%d" % d["maxhp"]) if d["maxhp"] else "-"))
    pet_html = "".join(pet_rows) or "<tr><td colspan='7' class='hint'>无回合数据</td></tr>"
    # 技能
    total_sk = sum(p["skills"].values()) or 1
    sk_rows = []
    for ski, c in p["skills"].most_common(20):
        nm, cat = _skill_name(ski, skill_meta)
        sk_rows.append("<tr><td>%s</td><td>%s</td><td>%d</td><td>%.0f%%</td></tr>"
                       % (html.escape(nm), html.escape(cat or "-"), c,
                          100.0 * c / total_sk))
    sk_html = "".join(sk_rows) or "<tr><td colspan='4' class='hint'>无出招数据</td></tr>"
    # 对手
    opp_rows = []
    for sp, c in p["opps"].most_common(20):
        w = p["opp_wins"].get(sp, 0)
        opp_rows.append("<tr><td>%s</td><td>%d</td><td>%d</td><td class='ok'>%s</td></tr>"
                        % (html.escape(sp_label(sp)), c, w, pct(w, c)))
    opp_html = "".join(opp_rows) or "<tr><td colspan='4' class='hint'>无对手数据</td></tr>"
    # 最近对局
    brows = "".join(
        "<tr><td><a href='/battle?uid=%s&ts=%s'>%s</a></td><td>%s</td>"
        "<td>%d</td><td>%ss</td><td class='%s'>%s</td></tr>" % (
            urllib.parse.quote(uid), urllib.parse.quote(str(r["ts"])),
            html.escape(str(r["ts"]) or "-"), html.escape(str(r["mode"])),
            r["rounds"], r["dur"], "ok" if r["won"] else "bad",
            html.escape(str(r["result"])))
        for r in p["recent"][:20])
    hours = "、".join("%s点×%d" % (h, c) for h, c in p["hours"].most_common(4)) or "-"
    modes = "、".join("%s×%d" % (k, v) for k, v in p["modes"].most_common()) or "-"
    vers = "、".join("%s×%d" % (k, v) for k, v in p["versions"].most_common(4)) or "-"
    avg_round = (sum(p["rounds"]) / len(p["rounds"])) if p["rounds"] else 0
    avg_dur = (sum(p["durs"]) / len(p["durs"])) if p["durs"] else 0
    body = """<h3>账号画像 · %s</h3>
<div class="cards">
<div class="card"><div class="k">对局</div><div class="v">%d</div></div>
<div class="card"><div class="k">胜率</div><div class="v ok">%s</div></div>
<div class="card"><div class="k">平均回合</div><div class="v">%.1f</div></div>
<div class="card"><div class="k">平均耗时</div><div class="v">%.0fs</div></div>
<div class="card"><div class="k">版本</div><div class="v">%s</div></div>
<div class="card"><div class="k">最近活跃</div><div class="v">%s</div></div>
</div>
<div class="hint">打法：%s ｜ 模式：%s ｜ 活跃时段：%s</div>
<a class="btn2" href="/account?uid=%s">账号详情</a>
<a class="btn2" href="/battles?uid=%s">该账号对局</a>
<a class="btn2" href="/profiles">返回画像列表</a>
<h4>常用阵容（按出战次数）</h4>
<table><tr><th>阵容</th><th>场次</th><th>胜</th><th>胜率</th></tr>%s</table>
<h4>常用精灵与配置（日志可提取部分）</h4>
<table><tr><th>精灵</th><th>出场</th><th>胜</th><th>胜率</th><th>首发</th>
<th>常用技能</th><th>观察HP上限</th></tr>%s</table>
<div class="hint">配置说明：只能提取「出战精灵 / 使用过的技能 / 血量上限」；
刻印、性格、学习力、个体值日志不含，无法还原。</div>
<h4>技能使用 Top 20</h4>
<table><tr><th>技能</th><th>类别</th><th>次数</th><th>占比</th></tr>%s</table>
<h4>对手精灵（该对手出场时我方胜率）</h4>
<table><tr><th>对手精灵</th><th>出场</th><th>我方胜</th><th>胜率</th></tr>%s</table>
<h4>最近对局</h4>
<table><tr><th>时间</th><th>模式</th><th>回合</th><th>耗时</th><th>结果</th></tr>%s</table>""" % (
        html.escape(uid), games, pct(wins, games), avg_round, avg_dur,
        html.escape(vers), html.escape(p["recent"][0]["ts"] if p["recent"] else "-"),
        html.escape(_style(p)), html.escape(modes), html.escape(hours),
        urllib.parse.quote(uid), urllib.parse.quote(uid),
        line_html, pet_html, sk_html, opp_html, brows)
    return body
