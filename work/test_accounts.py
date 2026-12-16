# -*- coding: utf-8 -*-
"""逐个测试其他账号：登录 → 尝试进巅峰/匹配（最多 1 局/150s）→ 记录情况。"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

WORK = r"E:\seer研究室\work"
EXE = os.path.join(WORK, "dist", "SeerPeakClient", "SeerPeakClient.exe")
USERDATA = os.path.join(WORK, "dist", "SeerPeakClient", "userdata")
LOG = os.path.join(WORK, "account_tests.log")
UIDS = [918384667, 916411792, 919067599, 905768094, 926097051]

sys.path.insert(0, WORK)
import token_import as TI  # noqa: E402

fh = open(LOG, "w", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def test_one(uid):
    w("===== 账号 %d =====" % uid)
    os.makedirs(USERDATA, exist_ok=True)
    ok, msg = False, ""
    try:
        ok, msg = TI.import_token(str(uid))
        w("token 导入: %s %s" % (ok, str(msg)[:100]))
    except Exception as e:  # noqa: BLE001
        w("token 导入异常: %r" % (str(e)[:100],))
    src = os.path.join(WORK, "cred_%d_fresh.json" % uid)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(USERDATA, "cred_%d_fresh.json" % uid))
    if not ok:
        w("跳过（无可用 token）")
        return {"uid": uid, "login": False, "result": "no_token"}
    st = {"online": False, "error": False, "done": 0, "msgs": [],
          "peak_ok": False, "match": False, "rejected": False}
    proc = subprocess.Popen([EXE, "--mode", "daemon"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)

    def reader():
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            if "@@EVT@@" not in line:
                continue
            try:
                ev = json.loads(line.split("@@EVT@@", 1)[1])
            except Exception:  # noqa: BLE001
                continue
            t = ev.get("type")
            if t == "status":
                s = ev.get("state")
                if s == "online":
                    st["online"] = True
                if s == "error":
                    st["error"] = True
                    st["msgs"].append("error:" + str(ev.get("msg")))
            elif t == "log":
                m = ev.get("line") or ""
                if any(k in m for k in ("进巅峰成功", "匹配成功", "匹配被服务器拒绝",
                                        "45137", "45139", "禁赛", "局结果",
                                        "匹配失败", "频率限制", "登录成功")):
                    st["msgs"].append(m)
                    if "进巅峰成功" in m:
                        st["peak_ok"] = True
                    if "匹配成功" in m:
                        st["match"] = True
                    if "匹配被服务器拒绝" in m or "禁赛" in m:
                        st["rejected"] = True
                    if "局结果" in m:
                        st["done"] += 1

    threading.Thread(target=reader, daemon=True).start()
    time.sleep(2)
    try:
        proc.stdin.write(json.dumps({"cmd": "login", "uid": uid,
                                     "mode": 1, "field": 1}) + "\n")
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    t0 = time.time()
    while time.time() - t0 < 70:
        if st["online"] or st["error"]:
            break
        time.sleep(0.5)
    if not st["online"]:
        w("登录失败：%s" % " | ".join(st["msgs"][-3:]))
        _quit(proc)
        return {"uid": uid, "login": False, "result": "login_fail"}
    w("登录成功，尝试进巅峰+匹配（最多 150 秒）")
    try:
        proc.stdin.write(json.dumps({"cmd": "start", "rounds": 1,
                                     "daily_max": 150, "max_battle_sec": 180}) + "\n")
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    t1 = time.time()
    while time.time() - t1 < 150:
        if st["done"] or st["rejected"] or st["error"]:
            break
        time.sleep(1)
    for m in st["msgs"][-8:]:
        w("  " + m[:200])
    try:
        proc.stdin.write('{"cmd":"stop"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(5)
    _quit(proc)
    if st["rejected"]:
        res = "禁赛/匹配被拒"
    elif st["done"]:
        res = "完成对局"
    elif st["match"]:
        res = "匹配成功但未打完"
    elif st["peak_ok"]:
        res = "进巅峰OK但未匹配"
    else:
        res = "进巅峰失败/超时"
    w("结论：%s" % res)
    return {"uid": uid, "login": True, "result": res}


def _quit(proc):
    try:
        proc.stdin.write('{"cmd":"quit"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(2)
    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass


def main():
    results = []
    for uid in UIDS:
        try:
            results.append(test_one(uid))
        except Exception as e:  # noqa: BLE001
            w("账号 %d 异常: %r" % (uid, str(e)[:120]))
            results.append({"uid": uid, "login": False, "result": "exception"})
        time.sleep(3)
    w("===== 汇总 =====")
    for r in results:
        w("  %d: login=%s result=%s" % (r["uid"], r["login"], r["result"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
