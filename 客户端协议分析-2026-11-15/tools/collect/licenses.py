"""M7：授权台账（卡密登记/到期计算）。"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import paths  # noqa: E402

LEDGER = os.path.join(paths.CAPTURE, "licenses.json")


def _load() -> list:
    try:
        with open(LEDGER, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, list) else []
    except Exception:                                # noqa: BLE001
        return []


def _save(items: list):
    try:
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        with open(LEDGER, "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False, indent=1)
    except Exception:                                # noqa: BLE001
        pass


def record(code: str, days: int, machine: str = "", uid: str = "",
           features: str = "all", note: str = "", customer: str = "") -> dict:
    items = _load()
    now = time.time()
    entry = {
        "code": code,
        "masked": code[:12] + "…" + code[-6:] if len(code) > 20 else code,
        "days": int(days),
        "machine": machine,
        "uid": uid,
        "features": features,
        "note": note,
        "customer": customer,
        "created": now,
        "expire": now + int(days) * 86400,
    }
    items = [x for x in items if x.get("code") != code] + [entry]
    _save(items)
    return entry


def list_ledger() -> list:
    now = time.time()
    out = []
    for x in _load():
        exp = float(x.get("expire") or 0)
        left = (exp - now) / 86400.0
        status = "已过期" if left < 0 else ("即将到期" if left <= 7 else "正常")
        y = dict(x)
        y["days_left"] = round(left, 1)
        y["status"] = status
        y["expire_str"] = time.strftime("%Y-%m-%d", time.localtime(exp)) if exp else "-"
        out.append(y)
    out.sort(key=lambda z: float(z.get("expire") or 0))
    return out


def stats() -> dict:
    items = list_ledger()
    return {
        "total": len(items),
        "active": sum(1 for x in items if x["status"] == "正常"),
        "soon": sum(1 for x in items if x["status"] == "即将到期"),
        "expired": sum(1 for x in items if x["status"] == "已过期"),
        "bound": sum(1 for x in items if x.get("machine")),
    }


if __name__ == "__main__":
    print(json.dumps(list_ledger(), ensure_ascii=False, indent=1)[:800])
