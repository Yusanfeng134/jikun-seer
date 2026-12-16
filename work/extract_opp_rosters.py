# -*- coding: utf-8 -*-
"""提取历史日志中的真实对手阵容（含 species），保存为 JSON 供 BP 离线评估。

匹配行格式（flash_bot 新版）：
  对手宠物 12: ['69322A3B(种1245)', '6967BEF3(种1235)', ...]
并向前回溯最近的「匹配成功 mode=X」判断模式（1=3v3, 2=6v6）。
"""
import glob
import json
import os
import re

WORK = r"E:\seer研究室\work"
OUT = os.path.join(WORK, "real_opp_rosters.json")

RE_PETS = re.compile(r"对手宠物 (\d+): \[(.*)\]")
RE_ITEM = re.compile(r"([0-9A-Fa-f]{8})\(种([0-9A-Fa-f]{4})\)")
RE_MODE = re.compile(r"匹配成功 mode=(\d)")


def main():
    rosters = []
    files = []
    for pat in ("test_916_*.txt", "test_918_*.txt", "auto_validate_batch_*.txt",
                "peak_watch_batch_*.txt", "test_916_6v6_*.txt"):
        files.extend(glob.glob(os.path.join(WORK, pat)))
    files = sorted(set(files))
    for path in files:
        mode = 0
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    m = RE_MODE.search(ln)
                    if m:
                        mode = int(m.group(1))
                        continue
                    m = RE_PETS.search(ln)
                    if not m:
                        continue
                    items = RE_ITEM.findall(m.group(2))
                    if not items:
                        continue
                    roster = [{"catchTime": int(ct, 16), "species": int(sp, 16)}
                              for ct, sp in items]
                    rosters.append({"file": os.path.basename(path),
                                    "mode": mode or 1, "pets": roster})
        except OSError:
            continue
    # 去重（同一对手阵容可能重复出现）
    seen = set()
    uniq = []
    for r in rosters:
        key = tuple(sorted(p["species"] for p in r["pets"]))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    json.dump(uniq, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("扫描 %d 个日志，提取对手阵容 %d 个（去重后 %d）→ %s"
          % (len(files), len(rosters), len(uniq), OUT))
    from collections import Counter
    print("模式分布:", dict(Counter(r["mode"] for r in uniq)))


if __name__ == "__main__":
    main()
