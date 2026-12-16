# -*- coding: utf-8 -*-
"""用旧项目（tools/collect）的 PeakRunner 以小号身份跑真实 3v3，
验证其 BP/战斗实现能否在当前服务器完成一局。

只读引用旧项目代码；运行期写目录全部改到 E:\seer研究室\work\old_pktcap。
"""
import json
import os
import sys
import time

COLLECT = r"E:\seer研究室\work\collect_mod"
sys.path.insert(0, COLLECT)
sys.path.insert(0, r"E:\seer研究室\work")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")

WORK = r"E:\seer研究室\work"
OUT = os.path.join(WORK, "old_pktcap")
os.makedirs(OUT, exist_ok=True)

import paths  # noqa: E402

# 运行期写目录改为工作区；模板文件从旧项目 runtime 只读复制
paths.PKTCAP = OUT
paths.RUNTIME = OUT
paths.LOGS = OUT
paths.TMP = OUT
paths.CAPTURE = r"E:\seer研究室\客户端协议分析-2026-11-15\capture"

import shutil  # noqa: E402
_SRC = r"C:\pktcap"
for _fn in ("login_1001.bin", "login_1001_new.bin", "prejoin_seq.json",
            "full_init_seq.json", "peak_stats.json"):
    _s = os.path.join(_SRC, _fn)
    _d = os.path.join(OUT, _fn)
    if os.path.isfile(_s) and not os.path.isfile(_d):
        try:
            shutil.copyfile(_s, _d)
        except Exception as e:
            print("copy fail", _fn, e)

from peak_runner import PeakRunner  # noqa: E402

UID = int(sys.argv[3]) if len(sys.argv) > 3 else 916411792
_CRED_MAP = {
    916411792: "cred_small_fresh.json",
    926097051: "cred_926097051_fresh.json",
    919067599: "cred_fresh.json",
}
CRED = os.path.join(WORK, _CRED_MAP.get(UID, "cred_small_fresh.json"))


def main():
    mode = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 600.0
    cred = json.load(open(CRED, encoding="utf-8"))
    cfg = {
        "uid": UID,
        "duid": cred.get("duid") or "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
        "refresh_token": cred.get("refresh_token"),
        "appid": cred.get("appid") or "20210906002",
    }
    logf = open(os.path.join(WORK, "old_peak_run.log"), "w", encoding="utf-8")

    def log(m):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    log("旧项目 PeakRunner 启动 mode=%d uid=%d" % (mode, cfg["uid"]))
    r = PeakRunner(log=log, mode=mode, cfg=cfg)
    if not r.start():
        log("启动失败: state=%s" % r.state)
        return 1
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(10)
            log("state=%s in_battle=%s stats=%s"
                % (r.state, r.in_battle, r.stats))
            if not r.running:
                log("运行结束")
                break
    finally:
        try:
            r.stop()
        except Exception:
            pass
        log("汇总 stats=%s" % (r.stats,))
        logf.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
