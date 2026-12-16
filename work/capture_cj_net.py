# -*- coding: utf-8 -*-
"""重聚 6v6 网络抓包（需管理员运行；使用 pydivert/WinDivert，不注入进程，
对被保护进程同样有效）

用法（管理员 CMD/PowerShell）：
  C:\py312\python.exe -X utf8 E:\seer研究室\work\capture_cj_net.py [秒数，默认 480]

流程建议：
  1. 先关闭当前重聚
  2. 运行本脚本（会提示"开始抓包"）
  3. 打开重聚 → 登录 → 开一局 6v6
  4. 抓够时间自动结束

输出：
  E:\seer研究室\work\frida_cj_out\net_<时间>.log
  行格式：<时间> <C2S|S2C> <src> <dst> <hex>
"""
import io
import os
import sys
import time

try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace", line_buffering=True)
except Exception:
    pass

OUT = r"E:\seer研究室\work\frida_cj_out"
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 480
os.makedirs(OUT, exist_ok=True)
TS = time.strftime("%Y%m%d_%H%M%S")
RAW = os.path.join(OUT, "net_%s.log" % TS)

# 赛尔号相关网段（游戏服 + 网关）
GAME_NET_PREFIXES = (
    "101.", "111.", "124.", "119.", "121.", "140.143", "162.62",
    "175.24", "150.158", "114.132", "106.52", "1.12", "43.140",
)

logf = open(RAW, "w", encoding="utf-8")
RUNLOG = os.path.join(OUT, "net_run_%s.log" % TS)
runf = open(RUNLOG, "w", encoding="utf-8")
def rlog(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    runf.write(line + "\n"); runf.flush()


def log(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)


GAME_PREFIXES = ("101.", "111.", "124.", "119.", "121.", "140.143.", "162.62.",
                 "175.24.", "150.158.", "114.132.", "106.52.", "43.140.", "1.12.")


def is_game_pair(pkt):
    try:
        for ip in (pkt.src_addr, pkt.dst_addr):
            if ip and any(ip.startswith(g) for g in GAME_PREFIXES):
                return True
    except Exception:
        pass
    return False


def _unused_is_game_pair(pkt):
    try:
        src, dst = pkt.src_addr, pkt.dst_addr
        sp = pkt.src_port
        dp = pkt.dst_port
    except Exception:
        return False
    # 游戏服端口段 1200-1450 / 网关 1863
    game_ports = (1200 <= sp <= 1450) or (1200 <= dp <= 1450) or sp == 1863 or dp == 1863
    if not game_ports:
        return False
    return True


def main():
    try:
        import ctypes
        if not ctypes.windll.shell32.IsUserAnAdmin():
            rlog("❌ 不是管理员权限：抓不到包。请用「以管理员身份运行」重新执行 抓重聚6v6_v2.cmd")
            print("\n❌ 不是管理员权限，无法抓包！请关闭本窗口，右键 抓重聚6v6_v2.cmd → 以管理员身份运行\n", flush=True)
            try:
                input("按回车退出...")
            except Exception:
                pass
            return 4
    except Exception:
        pass
    try:
        import pydivert
    except Exception as e:
        rlog("import pydivert 失败: %r" % e)
        return 2
    log("=" * 70)
    log("重聚网络抓包  duration=%ds  pydivert 模式（无需注入进程）" % DURATION)
    log("输出: %s" % RAW)
    log("请现在打开重聚并登录，然后开一局 6v6…")
    log("=" * 70)

    # 只抓 TCP 1200-1450 端口及 1863 网关
    flt = "tcp"
    t0 = time.time()
    n = 0
    total = 0
    try:
        with pydivert.WinDivert(flt) as w:
            w.set_param(pydivert.Param.QUEUE_TIME, 1000)
            w.set_param(pydivert.Param.QUEUE_SIZE, 8192)
            while time.time() - t0 < DURATION:
                try:
                    pkt = w.recv()
                except Exception:
                    continue
                try:
                    payload = bytes(pkt.payload or b"")
                    if payload and not is_game_pair(pkt):
                        payload = b""
                    if payload:
                        src = "%s:%d" % (pkt.src_addr, pkt.src_port)
                        dst = "%s:%d" % (pkt.dst_addr, pkt.dst_port)
                        direction = "C2S" if (1200 <= pkt.dst_port <= 1450 or pkt.dst_port == 1863) else "S2C"
                        logf.write("%s %s %s %s %s\n" % (
                            "%.3f" % (time.time() - t0), direction, src, dst, payload.hex()))
                        logf.flush()
                        n += 1
                        total += len(payload)
                except Exception:
                    pass
                finally:
                    try:
                        w.send(pkt)
                    except Exception:
                        pass
                if n % 200 == 0 and n:
                    log("  已抓 %d 段 / %d 字节" % (n, total))
    except Exception as e:
        rlog("抓包异常: %r" % (e,))
        rlog("若提示需要管理员/驱动：请用管理员终端运行本脚本")
        return 3
    log("抓包结束: %d 段 / %d 字节" % (n, total))
    log("文件: %s" % RAW)
    logf.close()
    try:
        input("按回车退出...")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print(tb, flush=True)
        try:
            rlog("崩在 __main__:\n" + tb)
        except Exception:
            pass
        rc = 9
    raise SystemExit(rc)
