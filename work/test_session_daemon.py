# -*- coding: utf-8 -*-
"""测试 session_daemon：登录 → 开始（预期进巅峰被拒）→ 退出。"""
import json
import subprocess
import sys
import threading
import time

PY = r"C:\py312\python.exe"
DAEMON = r"E:\seer研究室\work\session_daemon.py"
UID = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667


def main():
    proc = subprocess.Popen([PY, "-X", "utf8", DAEMON], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace",
                            bufsize=1, cwd=r"E:\seer研究室\work")
    events = []

    def reader():
        for line in proc.stdout:
            line = line.rstrip("\n")
            if line.startswith("@@EVT@@"):
                try:
                    ev = json.loads(line[7:])
                except Exception:  # noqa: BLE001
                    continue
                events.append(ev)
                if ev.get("type") == "status":
                    print("STATUS", ev.get("state"), "pets=", ev.get("pets"),
                          "server=", ev.get("server"), "msg=", ev.get("msg"))
                elif ev.get("type") == "log":
                    print(ev.get("line"))

    threading.Thread(target=reader, daemon=True).start()

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    time.sleep(1.0)
    send({"cmd": "login", "uid": UID, "mode": 1, "field": 1})
    deadline = time.time() + 45
    while time.time() < deadline:
        if any(e.get("type") == "status" and e.get("state") in ("online", "error")
               for e in events):
            break
        time.sleep(0.5)
    online = any(e.get("type") == "status" and e.get("state") == "online"
                 for e in events)
    if not online:
        print("登录失败")
        send({"cmd": "quit"})
        time.sleep(1)
        proc.terminate()
        return 1
    print("--- 登录成功，测试 开始（预期 45137 被拒）---")
    send({"cmd": "start", "rounds": 1})
    time.sleep(25)
    print("--- 测试 退出 ---")
    send({"cmd": "logout"})
    time.sleep(3)
    send({"cmd": "quit"})
    time.sleep(1)
    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    ok = any(e.get("type") == "status" and e.get("msg") == "已退出" for e in events)
    print("退出成功:", ok, " 事件数:", len(events))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
