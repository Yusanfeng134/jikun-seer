"""对手画像：记录对手 uid / 出招序列 / 出招间隔，判定是否为脚本或熟人。

输出：C:\\pktcap\\opponents.json
      { "<uid>": {"matches": n, "last": "时间", "skills": [..], "intervals": [..]} }
"""

from __future__ import annotations

import json
import os
import time

PATH = r"C:\pktcap\opponents.json"


class OppProfile:
    def __init__(self, log=print):
        self.log = log
        self.data = {}
        self.cur_uid = 0
        self.cur_skills = []
        self.cur_times = []
        try:
            if os.path.exists(PATH):
                self.data = json.load(open(PATH, encoding="utf-8"))
        except Exception:                            # noqa: BLE001
            self.data = {}

    # ---------------------------------------------------------------- 记录
    def set_opponent(self, uid):
        if not uid:
            return
        self.cur_uid = int(uid)
        self.cur_skills = []
        self.cur_times = []

    def on_round(self, skill_id, ts=None):
        if not self.cur_uid or not skill_id:
            return
        self.cur_skills.append(int(skill_id))
        self.cur_times.append(float(ts or time.time()))

    def finish_match(self):
        if not self.cur_uid:
            return None
        rec = self.data.setdefault(str(self.cur_uid),
                                   {"matches": 0, "skills": [], "intervals": []})
        rec["matches"] = int(rec.get("matches", 0)) + 1
        rec["last"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        rec["skills"] = (list(rec.get("skills", [])) + self.cur_skills)[-40:]
        if len(self.cur_times) >= 2:
            gaps = [round(self.cur_times[i + 1] - self.cur_times[i], 1)
                    for i in range(len(self.cur_times) - 1)]
            rec["intervals"] = (list(rec.get("intervals", [])) + gaps)[-20:]
        tag = self.classify(self.cur_uid)
        self.log("   对手 uid=%d 第 %d 次遇到，判定：%s"
                 % (self.cur_uid, rec["matches"], tag))
        self._save()
        uid, skills = self.cur_uid, list(self.cur_skills)
        self.cur_uid = 0
        self.cur_skills = []
        self.cur_times = []
        return uid, skills

    # ---------------------------------------------------------------- 判定
    def classify(self, uid):
        rec = self.data.get(str(uid)) or {}
        intervals = rec.get("intervals") or []
        skills = rec.get("skills") or []
        if len(intervals) >= 3:
            avg = sum(intervals) / len(intervals)
            spread = max(intervals) - min(intervals)
            if spread <= 1.5 and avg <= 4:
                return "疑似脚本（出招间隔稳定 %.1fs）" % avg
        if len(skills) >= 6:
            # 技能重复度高
            uniq = len(set(skills[-12:]))
            if uniq <= 4:
                return "疑似脚本（技能高度重复）"
        if int(rec.get("matches", 0)) >= 3:
            return "老对手（遇到 %d 次）" % rec["matches"]
        return "普通玩家"

    def _save(self):
        try:
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            json.dump(self.data, open(PATH, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
        except Exception:                            # noqa: BLE001
            pass


# ---------------------------------------------------------------- M3：对手阵容记忆
def _load_raw() -> dict:
    try:
        if os.path.exists(PATH):
            return json.load(open(PATH, encoding="utf-8")) or {}
    except Exception:                                # noqa: BLE001
        pass
    return {}


def _save_raw(data: dict):
    try:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    except Exception:                                # noqa: BLE001
        pass


def save_lineup(uid: int, names: list, max_keep: int = 8):
    """记住某对手最近的出阵精灵名（M3）。"""
    uid = int(uid or 0)
    names = [n for n in (names or []) if n]
    if not uid or not names:
        return
    data = _load_raw()
    rec = data.setdefault(str(uid), {})
    rec["lineup"] = names[:max_keep]
    rec["lineup_ts"] = int(time.time())
    _save_raw(data)


def get_lineup(uid: int) -> list:
    rec = _load_raw().get(str(int(uid or 0))) or {}
    return list(rec.get("lineup") or [])


def set_result(uid: int, result: str):
    """累计对该对手的胜负（用于危险度）。"""
    uid = int(uid or 0)
    if not uid:
        return
    data = _load_raw()
    rec = data.setdefault(str(uid), {})
    w = int(rec.get("wins") or 0)
    l = int(rec.get("losses") or 0)
    if result == "win":
        w += 1
    elif result == "lose":
        l += 1
    rec["wins"], rec["losses"] = w, l
    _save_raw(data)


def danger_level(uid: int) -> str:
    """danger / normal / unknown"""
    rec = _load_raw().get(str(int(uid or 0))) or {}
    w = int(rec.get("wins") or 0)
    l = int(rec.get("losses") or 0)
    n = w + l
    if n < 2:
        return "unknown"
    rate = w / n
    return "danger" if rate <= 0.4 else "normal"


def danger_list() -> list:
    """所有危险对手（胜率 ≤40%，≥2 局）。"""
    out = []
    for uid, rec in _load_raw().items():
        w = int(rec.get("wins") or 0)
        l = int(rec.get("losses") or 0)
        n = w + l
        if n >= 2 and (w / n) <= 0.4:
            out.append({"uid": uid, "wins": w, "losses": l,
                        "rate": round(100.0 * w / n, 1),
                        "lineup": rec.get("lineup") or []})
    out.sort(key=lambda x: x["rate"])
    return out
