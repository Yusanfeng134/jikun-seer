"""脚本包校验器（规范 v1.0）。

用法：
    python script_lint.py "seer_cfg/Peak/<方案名>"
    python script_lint.py --all
"""

from __future__ import annotations

import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

PEAK_ROOT = r"E:\seer研究室\seer_cfg\Peak"
TABLES = ("循环", "登场", "击杀", "中切登场", "死切登场")
SWITCH_TOKENS = {"切走", "特判切走"}
ITEM_TOKENS = {"hp", "pp"}
SECTION = re.compile(r"^\[(.+?)\]\s*$")


def _load_skill_ids():
    ids = set()
    path = r"E:\seer研究室\seer_cfg\json\moves.ini"
    try:
        with open(path, encoding="gbk", errors="replace") as fh:
            for line in fh:
                m = re.match(r"^\[(\d+)\]", line)
                if m:
                    ids.add(int(m.group(1)))
    except OSError:
        pass
    return ids


_SKILL_IDS = _load_skill_ids()


def _read(path):
    for enc in ("gbk", "utf-8"):
        try:
            return open(path, encoding=enc).read()
        except (UnicodeDecodeError, OSError):
            continue
    return ""


def lint_package(pkg_dir):
    name = os.path.basename(pkg_dir.rstrip("\\/"))
    report = {"name": name, "pets": 0, "with_loop": 0, "rules": 0,
              "switch_rules": 0, "coverage": {}, "warnings": [], "errors": []}

    pet_dir = os.path.join(pkg_dir, "精灵出招")
    if not os.path.isdir(pet_dir):
        report["errors"].append("缺少 精灵出招/ 目录")
        return report

    meta = {}
    meta_path = os.path.join(pkg_dir, "meta.ini")
    if os.path.exists(meta_path):
        for line in _read(meta_path).splitlines():
            if "=" in line and not line.strip().startswith(";"):
                k, _, v = line.partition("=")
                meta[k.strip()] = v.split(";")[0].strip()
    report["meta"] = meta

    files = [f for f in os.listdir(pet_dir) if f.lower().endswith(".ini")]
    report["pets"] = len(files)

    for f in files:
        pet = f[:-4]
        txt = _read(os.path.join(pet_dir, f))
        cur = None
        seen_tables = set()
        for lineno, raw in enumerate(txt.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith(";"):
                continue
            m = SECTION.match(line)
            if m:
                cur = m.group(1).strip()
                if cur in TABLES:
                    seen_tables.add(cur)
                    report["coverage"][cur] = report["coverage"].get(cur, 0) + 1
                else:
                    report["warnings"].append(
                        "%s:%d 未知表名 [%s]" % (pet, lineno, cur))
                continue
            if "=" not in line:
                continue
            if cur == "技能":
                _check_tokens(report, pet, lineno, line.split("=", 1)[1])
                report["rules"] += 1
            elif cur in TABLES:
                left, _, right = line.partition("=")
                if left.strip() == "技能":
                    _check_tokens(report, pet, lineno, right)
                else:
                    if not left.strip().isdigit():
                        report["warnings"].append(
                            "%s:%d 对位键不是数字: %s" % (pet, lineno, left.strip()))
                        continue
                    _check_tokens(report, pet, lineno, right)
                report["rules"] += 1
        if "循环" not in seen_tables:
            report["warnings"].append("%s 缺少 [循环] 表" % pet)
        else:
            report["with_loop"] += 1

    sw = os.path.join(pkg_dir, "切换.ini")
    if os.path.exists(sw):
        for line in _read(sw).splitlines():
            if "=" in line and not line.strip().startswith(";"):
                report["switch_rules"] += 1
    else:
        report["warnings"].append("缺少 切换.ini（换人将使用默认顺序）")

    return report


def _check_tokens(report, pet, lineno, text):
    for tok in re.split(r"[\s,;]+", text.strip()):
        if not tok:
            continue
        if tok.isdigit():
            n = int(tok)
            if n in (1000001,) or n >= 100000:
                continue
            if 5 < n < 100000 and n not in _SKILL_IDS:
                report["warnings"].append(
                    "%s:%d token %s 既不是技能槽也不是已知技能ID"
                    % (pet, lineno, tok))
        elif tok in SWITCH_TOKENS or tok in ITEM_TOKENS:
            continue
        else:
            report["warnings"].append("%s:%d 未知 token: %s" % (pet, lineno, tok))


def print_report(r):
    print("=" * 60)
    print("方案: %s" % r["name"])
    meta = r.get("meta") or {}
    if meta:
        print("作者: %s  版本: %s  模式: %s"
              % (meta.get("author", "?"), meta.get("version", "?"),
                 meta.get("mode", "?")))
    print("精灵: %d 只（有 [循环] 表 %d 只）" % (r["pets"], r["with_loop"]))
    print("规则: %d 条 / 切换: %d 条" % (r["rules"], r["switch_rules"]))
    cov = r["coverage"]
    print("表覆盖: " + "  ".join("%s=%d" % (t, cov.get(t, 0)) for t in TABLES))
    for e in r["errors"]:
        print("  ❌ %s" % e)
    for w in r["warnings"][:20]:
        print("  ⚠ %s" % w)
    if len(r["warnings"]) > 20:
        print("  ⚠ ... 另有 %d 条警告" % (len(r["warnings"]) - 20))
    if not r["errors"] and not r["warnings"]:
        print("  ✅ 校验通过")


def main(argv=None):
    argv = argv or sys.argv
    if len(argv) > 1 and argv[1] == "--all":
        pkgs = [os.path.join(PEAK_ROOT, d) for d in sorted(os.listdir(PEAK_ROOT))
                if os.path.isdir(os.path.join(PEAK_ROOT, d))]
    elif len(argv) > 1:
        pkgs = [argv[1]]
    else:
        print("用法: script_lint.py <方案目录> | --all")
        return 1
    for p in pkgs:
        if not os.path.isdir(p):
            print("目录不存在: %s" % p)
            continue
        print_report(lint_package(p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
