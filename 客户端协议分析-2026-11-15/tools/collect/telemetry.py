"""数据埋点：逐局 / 逐回合记录到 JSONL，并提供汇总查询。

存储：C:\\pktcap\\telemetry\\
    matches-YYYYMMDD.jsonl   每局一条记录（含逐回合明细）
"""

from __future__ import annotations
import paths  # noqa: E402

import collections
import glob
import json
import os
import time

DIR = os.path.join(paths.PKTCAP, "telemetry")


class Recorder:
    def __init__(self, log=print):
        self.log = log
        self.cur = None
        self.matches = []
        try:
            os.makedirs(DIR, exist_ok=True)
        except OSError:
            pass

    # ---------------------------------------------------------------- 生命周期
    def start_match(self, mode, my_uid, opp_uid=0, bp=None, scheme="",
                    inner=False):
        self.cur = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "mode": int(mode), "my_uid": int(my_uid), "opp_uid": int(opp_uid or 0),
            "bp": bp or {}, "rounds": [], "result": None, "round_num": 0,
            "scheme": scheme, "inner": bool(inner),
            "t0": time.time(),
        }

    def set_opponent(self, uid):
        if self.cur and uid:
            self.cur["opp_uid"] = int(uid)

    def on_round(self, rnd, my_pet, opp_pet, my_skill, opp_skill,
                 my_hp, opp_hp, my_max, opp_max, event=""):
        if not self.cur:
            return
        self.cur["rounds"].append({
            "r": int(rnd), "my_pet": my_pet, "opp_pet": opp_pet,
            "my_skill": my_skill, "opp_skill": opp_skill,
            "my_hp": int(my_hp or 0), "opp_hp": int(opp_hp or 0),
            "my_max": int(my_max or 0), "opp_max": int(opp_max or 0),
            "event": event, "ts": round(time.time(), 2),
        })
        self.cur["round_num"] = int(rnd)

    def end_match(self, result="", rounds=0):
        if not self.cur:
            return None
        rec = self.cur
        rec["result"] = result or "?"
        rec["round_num"] = rounds or rec.get("round_num", 0)
        rec["duration"] = round(time.time() - rec.pop("t0", time.time()), 1)
        self.cur = None
        self._append(rec)
        return rec

    def _append(self, rec):
        path = os.path.join(DIR, "matches-%s.jsonl" % time.strftime("%Y%m%d"))
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass


# ---------------------------------------------------------------- 查询
def load_matches(limit=500):
    out = []
    for f in sorted(glob.glob(os.path.join(DIR, "matches-*.jsonl"))):
        try:
            for line in open(f, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:                    # noqa: BLE001
                    continue
        except OSError:
            continue
    return out[-limit:]


def summary():
    ms = load_matches(5000)
    total = len(ms)
    inner_n = sum(1 for m in ms if m.get("inner"))
    win = sum(1 for m in ms if m.get("result") == "win")
    lose = sum(1 for m in ms if m.get("result") == "lose")
    draw = total - win - lose
    by_mode = collections.Counter(str(m.get("mode")) for m in ms)
    by_opp = collections.Counter(str(m.get("opp_uid")) for m in ms)
    by_hour = collections.Counter((m.get("ts") or "")[11:13] for m in ms)
    avg_rounds = (sum(m.get("round_num") or 0 for m in ms) / total) if total else 0
    return {
        "total": total, "win": win, "lose": lose, "draw": draw,
        "inner_matches": inner_n,
        "rate": round(100.0 * win / total, 1) if total else 0.0,
        "avg_rounds": round(avg_rounds, 1),
        "by_mode": dict(by_mode), "by_hour": dict(by_hour),
        "top_opponents": by_opp.most_common(10),
        "recent": ms[-20:],
    }
