# -*- coding: utf-8 -*-
"""同一会话连续打 N 局：每局发一次 start(rounds=1)，打完自动发下一局。
用于短时间窗口内做稳定性验证（跳过异常中止局，继续下一局）。

用法: python multi_round.py [局数] [账号]
"""
import json
import subprocess
import sys
import threading
import time

WORK = r"E:\seer研究室\work"
EXE = WORK + r"\dist\SeerPeakClient\SeerPeakClient.exe"
LOG = WORK + r"\multi_round.log"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
UID = int(sys.argv[2]) if len(sys.argv) > 2 else 919067599
DEADLINE = sys.argv[3] if len(sys.argv) > 3 else "22:58"

fh = open(LOG, "w", encoding="utf-8")


def w(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def main():
    import os
    os.makedirs(WORK + r"\dist\SeerPeakClient\userdata", exist_ok=True)
    st = {"online": False, "error": False, "stopped": False, "msgs": [],
          "battle_end": None}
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
                msg = ev.get("msg") or ""
                if s == "online":
                    st["online"] = True
                    if "已停止" in msg or "空闲" in msg:
                        st["stopped"] = True
                if s == "error":
                    st["error"] = True
                    w("STATUS error: " + msg)
                if s == "offline":
                    st["stopped"] = True
            elif t == "log":
                m = ev.get("line") or ""
                if "战斗结束" in m:
                    st["battle_end"] = m
                if "局结果" in m:
                    st["msgs"].append(m)
                if any(k in m for k in ("局结果", "匹配失败", "匹配被拒", "连接断开",
                                        "安全认输", "主动认输", "无回执")):
                    w("  " + m[:200])

    threading.Thread(target=reader, daemon=True).start()
    time.sleep(2)
    proc.stdin.write(json.dumps({"cmd": "login", "uid": UID, "mode": 1,
                                 "field": 1}) + "\n")
    proc.stdin.flush()
    t0 = time.time()
    while time.time() - t0 < 75:
        if st["online"] or st["error"]:
            break
        time.sleep(0.5)
    if not st["online"]:
        w("登录失败")
        return 1
    w("登录成功，开始连续 %d 局" % N)
    games = 0
    for i in range(1, N + 1):
        now = time.localtime()
        hh, mm = [int(x) for x in DEADLINE.split(":")]
        if (now.tm_hour, now.tm_min) >= (hh, mm):
            w("到达截止时间，结束")
            break
        st["stopped"] = False
        st["battle_end"] = None
        w("== 第 %d 局开始 ==" % i)
        try:
            proc.stdin.write(json.dumps({"cmd": "start", "rounds": 1,
                                         "daily_max": 150, "max_battle_sec": 240,
                                         "max_per_hour": 20, "min_gap": 60}) + "\n")
            proc.stdin.flush()
        except Exception:  # noqa: BLE001
            w("发送 start 失败")
            break
        t1 = time.time()
        got = False
        while time.time() - t1 < 300:
            if st["stopped"]:
                got = True
                break
            if st["error"]:
                break
            time.sleep(1)
        if st["battle_end"]:
            w("  本局结束: " + st["battle_end"][:180])
            games += 1
        else:
            w("  本局未正常结束（超时/中止），继续下一局")
        time.sleep(2)
    w("完成 %d 局，停止" % games)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
