"""在运行中的赛尔号客户端里捕获收发字节（Frida + IL2CPP 托管层 hook）。

用法（游戏已经启动后）：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\collect\\run_capture.py --out capture.bin --seconds 600

落盘格式（每块一条记录，可流式解析）：
    [u64 时间戳(us, 小端)] [1 字节方向 'C'/'S'] [u32 长度(大端)] [payload]

方向：C = 客户端→服务器；S = 服务器→客户端。
TCP 是字节流，单个块可能含半包/多包，用 seerproto.cli --stream 按方向分别重组。

按 Ctrl+C 提前结束；结束时打印统计。
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
import time

try:
    import frida
except ImportError:
    print("缺少 frida：pip install frida", file=sys.stderr)
    sys.exit(2)

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "frida_capture.js")

PROCESS_NAME_CANDIDATES = ["Seer.exe", "重聚脱机巅峰【2.9.1】.exe"]
# 绝不附加到启动器（Electron、且通常是提权进程）
EXCLUDE_SUBSTRINGS = ["Launcher", "launcher"]


def get_device():
    """frida 17 用 Device API（frida.get_process_list 已移除）。"""
    try:
        return frida.get_local_device()
    except Exception:  # noqa: BLE001
        return frida.get_device_manager().get_device()


def find_pid(candidates):
    try:
        device = get_device()
        procs = device.enumerate_processes()
    except Exception as e:  # noqa: BLE001
        print("枚举进程失败: %s" % e, file=sys.stderr)
        return None
    names = [(p.pid, p.name) for p in procs
             if not any(x in p.name for x in EXCLUDE_SUBSTRINGS)]
    for pid, name in names:
        if name in candidates:
            return pid, name
    # 退一步：模糊匹配（去掉扩展名后包含），同样排除启动器
    for pid, name in names:
        stem = name.lower()
        for c in candidates:
            base = c.split(".")[0].lower()
            if base and base in stem:
                return pid, name
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="赛尔号客户端收发包捕获")
    ap.add_argument("--out", default="capture.bin")
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--wait", type=int, default=0,
                    help="最多等多少秒让游戏进程出现（0=不等，立刻附加）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.exists(SCRIPT):
        print("找不到脚本 %s" % SCRIPT, file=sys.stderr)
        return 2

    got = find_pid(PROCESS_NAME_CANDIDATES)
    if not got and args.wait > 0:
        print("等待客户端进程出现（最多 %d 秒）… 候选：%s"
              % (args.wait, ", ".join(PROCESS_NAME_CANDIDATES)))
        deadline = time.time() + args.wait
        while time.time() < deadline:
            time.sleep(1.5)
            got = find_pid(PROCESS_NAME_CANDIDATES)
            if got:
                break
    if not got:
        print("未找到运行中的客户端进程（候选：%s）" % ", ".join(PROCESS_NAME_CANDIDATES),
              file=sys.stderr)
        print("请确认游戏已经进入登录/游戏画面。", file=sys.stderr)
        return 3
    pid, name = got
    print("附加到 %s (pid=%d)" % (name, pid))

    try:
        device = get_device()
        session = device.attach(pid)
    except Exception as e:  # noqa: BLE001
        print("附加失败: %s" % e, file=sys.stderr)
        return 4

    src = open(SCRIPT, "r", encoding="utf-8").read()
    script = session.create_script(src)

    stat = {"C": 0, "S": 0, "Cbytes": 0, "Sbytes": 0, "records": 0}
    out = open(args.out, "wb")
    t0 = time.time()

    def on_message(message, data):
        if message.get("type") == "error":
            print("[frida-error] %s" % message.get("description"), file=sys.stderr)
            return
        payload = message.get("payload") or {}
        t = payload.get("t")
        if t == "log":
            if not args.quiet:
                print("[js] %s" % payload.get("msg"))
        elif t == "err":
            print("[js-ERR] %s" % payload.get("msg"), file=sys.stderr)
        elif t == "data":
            direction = payload.get("dir")
            hexs = payload.get("hex") or ""
            try:
                raw = bytes.fromhex(hexs)
            except ValueError:
                return
            if direction not in ("C", "S") or not raw:
                return
            ts = int((time.time() - t0) * 1_000_000)
            out.write(struct.pack("<QB", ts, direction.encode()[0]))
            out.write(struct.pack(">I", len(raw)))
            out.write(raw)
            out.flush()
            stat[direction] += 1
            stat[direction + "bytes"] += len(raw)
            stat["records"] += 1

    script.on("message", on_message)
    script.load()

    print("捕获中… 输出 %s，最多 %d 秒（Ctrl+C 结束）" % (args.out, args.seconds))
    deadline = time.time() + args.seconds
    try:
        while time.time() < deadline:
            time.sleep(1.0)
            el = time.time() - t0
            sys.stdout.write(
                "\r  %ds  C:%d 块/%dB  S:%d 块/%dB"
                % (el, stat["C"], stat["Cbytes"], stat["S"], stat["Sbytes"]))
            sys.stdout.flush()
    except KeyboardInterrupt:
        print("\n已中断")
    finally:
        try:
            script.unload()
        except Exception:  # noqa: BLE001
            pass
        try:
            session.detach()
        except Exception:  # noqa: BLE001
            pass
        out.close()

    print("\n完成：%d 条记录，C=%d 块/%dB，S=%d 块/%dB"
          % (stat["records"], stat["C"], stat["Cbytes"], stat["S"], stat["Sbytes"]))
    if stat["records"] == 0:
        print("⚠️ 没抓到任何数据。下一步排查顺序：\n"
              "  1) 看上面的 [js] 日志有没有 'hooked ...' —— 若 hook 失败，说明方法名/程序集不对\n"
              "  2) 看 stats 里的 wsa 计数 —— 若 wsa 有增长但托管层为 0，说明流量走的是\n"
              "     WebSocket(endel.nativewebsocket) 或 Chromium(Vuplex)，需改 hook 点\n"
              "  3) 确认游戏真的在联网（不是停在启动器）", file=sys.stderr)
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main())
