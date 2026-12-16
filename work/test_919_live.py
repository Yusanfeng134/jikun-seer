# -*- coding: utf-8 -*-
"""919 实战：先关官方客户端 → 3v3 尝试一局；若 45137 被拒再试 6v6。"""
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
LOG = os.path.join(WORK, "live919_test.log")
UID = 919067599

fh = open(LOG, "w", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def phase(mode, field, label, seconds=170):
    w("===== 阶段：%s（mode=%d field=%d）=====" % (label, mode, field))
    os.makedirs(USERDATA, exist_ok=True)
    src = os.path.join(WORK, "cred_%d_fresh.json" % UID)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(USERDATA, "cred_%d_fresh.json" % UID))
    st = {"online": False, "error": False, "done": 0, "msgs": [], "status": []}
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
                st["status"].append("%s:%s" % (ev.get("state"), ev.get("msg")))
                if ev.get("state") == "online":
                    st["online"] = True
                if ev.get("state") == "error":
                    st["error"] = True
            elif t == "log":
                m = ev.get("line") or ""
                if any(k in m for k in ("登录成功", "进巅峰", "45137", "45139", "匹配",
                                        "禁赛", "局结果", "出招", "开战", "换宠",
                                        "技能", "无效", "回合", "战斗结束")):
                    st["msgs"].append(m)
                    w("  " + m[:220])
                if "局结果" in m:
                    st["done"] += 1

    threading.Thread(target=reader, daemon=True).start()
    time.sleep(2)
    try:
        proc.stdin.write(json.dumps({"cmd": "login", "uid": UID,
                                     "mode": mode, "field": field}) + "\n")
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    t0 = time.time()
    while time.time() - t0 < 75:
        if st["online"] or st["error"]:
            break
        time.sleep(0.5)
    if not st["online"]:
        w("登录失败：%s" % " | ".join(st["status"][-4:]))
        _quit(proc)
        return False
    w("登录成功，开始（1 局）")
    try:
        proc.stdin.write(json.dumps({"cmd": "start", "rounds": 1,
                                     "daily_max": 150,
                                     "max_battle_sec": 200}) + "\n")
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    t1 = time.time()
    while time.time() - t1 < seconds:
        if st["done"] or st["error"]:
            break
        time.sleep(1)
    try:
        proc.stdin.write('{"cmd":"stop"}\n')
        proc.stdin.flush()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(8)
    _quit(proc)
    w("阶段结束：done=%d" % st["done"])
    return st["done"] > 0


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
    try:
        sys.path.insert(0, WORK)
        import token_import as TI
        ok, msg = TI.import_token(str(UID))
        w("token 导入: %s %s" % (ok, str(msg)[:100]))
    except Exception as e:  # noqa: BLE001
        w("token 导入异常: %r" % (str(e)[:100],))
    # 3v3
    if phase(1, 1, "3v3 排位"):
        w("===== 3v3 成功完成一局，测试结束 =====")
        return 0
    w("3v3 未成功，改试 6v6")
    if phase(2, 11, "6v6 狂野"):
        w("===== 6v6 成功完成一局，测试结束 =====")
        return 0
    w("===== 两个模式都没打成（疑似禁赛/未开放） =====")
    return 1


if __name__ == "__main__":
    sys.exit(main())
