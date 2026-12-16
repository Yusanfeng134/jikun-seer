"""发卡工具（CLI）：批量生成激活码。

用法：
    python issue_keys.py --days 30 --count 10
    python issue_keys.py --days 30 --count 5 --machine c8e2a4659f6f --csv out.csv
    python issue_keys.py --days 90 --count 1 --uid 919067599
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import licensing  # noqa: E402
import licenses   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="有效期天数")
    ap.add_argument("--count", type=int, default=1, help="生成数量")
    ap.add_argument("--machine", default="", help="绑定机器码前 12 位（可空=不绑机）")
    ap.add_argument("--uid", default="", help="绑定米米号（可空）")
    ap.add_argument("--features", default="all", help="功能位：all/3v3/6v6")
    ap.add_argument("--csv", default="", help="导出 CSV 路径")
    args = ap.parse_args(argv)

    print("本机机器码（供参考）:", licensing.machine_id())
    print("有效期 %d 天，共 %d 张" % (args.days, args.count))
    codes = []
    for _ in range(args.count):
        codes.append(licensing.make_key(args.days, args.features, args.machine, args.uid))
    for i, c in enumerate(codes, 1):
        print("%3d. %s" % (i, c))
        try:
            licenses.record(c, args.days, machine=args.machine, uid=args.uid,
                            features=args.features)
        except Exception:                        # noqa: BLE001
            pass
    if args.csv:
        new = not os.path.exists(args.csv)
        with open(args.csv, "a", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["code", "days", "machine", "uid", "features",
                            "created"])
            for c in codes:
                w.writerow([c, args.days, args.machine, args.uid, args.features,
                            time.strftime("%Y-%m-%d %H:%M:%S")])
        print("已追加到:", args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
