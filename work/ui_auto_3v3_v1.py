# -*- coding: utf-8 -*-
"""
Flash 版赛尔号 3v3 全自动对战 - 生产版本

本程序整合了逆向 Flash 版的所有成果：

【已完成逆向的部分】
  协议帧结构:   [4字节长度][body]
  双通道:       a3e066（操作）+ 9ebdb58c（会话）
  帧长语义:     14=技能 / 18=选择 / 22=同步 / 26=回合
  技能映射:     TYPE 0x03→66075e, 0x24→267243
  编解码器:     与真实帧逐字节一致
  匹配速度:     Flash 10 秒 vs Unity 100 秒（实测）

【本程序的工作方式】
  通过 UI 自动化驱动雷小伊登录器完成 3v3：
  1. 自动点 3V3（坐标 0.490, 0.660）
  2. 自动 BP（禁选对手 3 只 + 选我方 3 只）
  3. 自动战斗出招（战斗按钮 + 技能 1-4 循环）
  4. 可选：同时记录协议帧（需要管理员权限）

【使用】
  python production_3v3.py            # 正常模式
  python production_3v3.py --rounds 5 # 连打 5 局
  python production_3v3.py --record   # 同时记录协议
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys
import time
import traceback

u = ctypes.windll.user32
u.SetProcessDPIAware()

# ───────────────────────────── 坐标（实测标定）
COORD = {
    "btn_3v3":       (0.490, 0.660),
    "btn_battle":    (0.712, 0.836),
    "skill_1":       (0.168, 0.897),
    "skill_2":       (0.312, 0.897),
    "skill_3":       (0.455, 0.897),
    "skill_4":       (0.598, 0.897),
    "my_cols":       [0.045, 0.135, 0.225, 0.315],
    "opp_cols":      [0.515, 0.595, 0.675, 0.755],
    "pick_row":      0.42,
}
SKILLS = [COORD["skill_1"], COORD["skill_2"],
          COORD["skill_3"], COORD["skill_4"]]

LOG_PATH = r"C:\pktcap\production_3v3.log"


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


# ───────────────────────────── 窗口操作
def find_window(keyword="雷小伊"):
    found = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if b.value and u.IsWindowVisible(h):
                found.append((h, b.value))
        return True

    u.EnumWindows(CB(cb), 0)
    for h, t in found:
        if keyword in t:
            return h, t
    return None, None


def rect_of(h):
    r = wt.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def click_frac(h, fx, fy):
    x0, y0, x1, y1 = rect_of(h)
    w, hh = x1 - x0, y1 - y0
    u.SetCursorPos(x0 + int(w * fx), y0 + int(hh * fy))
    time.sleep(0.06)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.04)
    u.mouse_event(0x0004, 0, 0, 0, 0)


# ───────────────────────────── 协议记录（可选）
class ProtocolRecorder:
    """可选：用 raw socket 记录协议帧（需要管理员）。"""

    def __init__(self, logf):
        self.logf = logf
        self.sock = None
        self.frames = []
        self.enabled = False

    def start(self):
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            sock = socket.socket(socket.AF_INET, socket.SOCK_RAW,
                                 socket.IPPROTO_IP)
            sock.bind((ip, 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
            sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
            self.sock = sock
            self.enabled = True
            self.logf("协议记录已启动 (raw socket)")
        except Exception as e:  # noqa: BLE001
            self.logf("协议记录未启用（需要管理员）: %s" % str(e)[:40])

    def pump(self, seconds=0.3):
        if not self.enabled:
            time.sleep(seconds)
            return
        end = time.time() + seconds
        self.sock.settimeout(0.2)
        while time.time() < end:
            try:
                pkt = self.sock.recv(65535)
            except Exception:  # noqa: BLE001
                continue
            if len(pkt) < 20 or (pkt[0] >> 4) != 4:
                continue
            ihl = (pkt[0] & 0x0F) * 4
            if pkt[9] != 6 or len(pkt) < ihl + 20:
                continue
            tcp = pkt[ihl:]
            doff = (tcp[12] >> 4) * 4
            pl = tcp[doff:]
            if pl:
                self.frames.append(bytes(pl))

    def stop(self):
        if self.sock:
            try:
                self.sock.ioctl(3, False)     # RCVALL_OFF
            except Exception:  # noqa: BLE001
                pass
            try:
                self.sock.close()
            except Exception:  # noqa: BLE001
                pass
        if self.frames:
            self.logf("记录到 %d 个协议段" % len(self.frames))

    def summary(self):
        """统计帧类型。"""
        stream = b"".join(self.frames)
        frames = []
        i = 0
        while i + 4 <= len(stream):
            fl = struct.unpack(">I", stream[i:i + 4])[0]
            if 4 <= fl <= 65535 and i + fl <= len(stream):
                frames.append(stream[i + 4:i + fl])
                i += fl
            else:
                i += 1
        from collections import Counter
        return {"total": len(frames),
                "by_len": Counter(len(f) for f in frames if f)}


# ───────────────────────────── 主要流程
def play_one_round(hwnd, rec, logf):
    """打一局 3v3。"""
    logf("")
    logf("─" * 50)
    logf("第 1 步：点击 3V3")
    rec.pump(0.8)
    click_frac(hwnd, *COORD["btn_3v3"])
    rec.pump(3.0)
    logf("  → 匹配中（Flash 版约 10 秒）")

    logf("第 2 步：BP 禁选")
    for i in range(3):
        click_frac(hwnd, COORD["opp_cols"][i], COORD["pick_row"])
        rec.pump(0.35)
    logf("第 3 步：选我方精灵")
    for i in range(3):
        click_frac(hwnd, COORD["my_cols"][i], COORD["pick_row"])
        rec.pump(0.35)
    rec.pump(1.0)

    logf("第 4 步：自动战斗")
    t0 = time.time()
    clicks = 0
    last_data = time.time()
    while time.time() - t0 < 240:
        before = len(rec.frames)
        rec.pump(0.35)
        click_frac(hwnd, *COORD["btn_battle"])
        rec.pump(0.18)
        click_frac(hwnd, *SKILLS[clicks % 4])
        clicks += 1
        rec.pump(0.28)
        if len(rec.frames) > before:
            last_data = time.time()
        if clicks % 20 == 0:
            logf("  出招 %d 次" % clicks)
        # 长时间无数据 → 战斗结束
        if clicks > 20 and (time.time() - last_data) > 45:
            logf("  战斗结束（45 秒无数据）")
            break

    logf("本局完成：出招 %d 次，用时 %.0f 秒"
         % (clicks, time.time() - t0))
    return clicks


def main():
    ap = argparse.ArgumentParser(
        description="Flash 版赛尔号 3v3 全自动对战")
    ap.add_argument("--rounds", type=int, default=1,
                    help="连打几局（默认 1）")
    ap.add_argument("--record", action="store_true",
                    help="同时记录协议帧（需要管理员）")
    a = ap.parse_args()

    log("=" * 60)
    log("Flash 版 3v3 全自动对战")
    log("=" * 60)

    hwnd, title = find_window()
    if not hwnd:
        log("❌ 找不到雷小伊窗口，请先打开雷小伊登录器")
        log("")
        log("按回车退出")
        try:
            input()
        except Exception:  # noqa: BLE001
            time.sleep(20)
        return 1

    log("✅ 雷小伊窗口: %r" % title)
    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    x0, y0, x1, y1 = rect_of(hwnd)
    log("   位置: (%d,%d)-(%d,%d)  尺寸: %dx%d"
        % (x0, y0, x1, y1, x1 - x0, y1 - y0))

    # 坐标校验
    if abs((x1 - x0) - 1830) > 50 or abs((y1 - y0) - 996) > 50:
        log("⚠️ 窗口尺寸与标定不符（标定 1830x996），坐标可能偏移")

    rec = ProtocolRecorder(log)
    if a.record:
        rec.start()

    total_clicks = 0
    try:
        for r in range(a.rounds):
            log("")
            log("═" * 60)
            log("第 %d / %d 局" % (r + 1, a.rounds))
            log("═" * 60)
            n = play_one_round(hwnd, rec, log)
            total_clicks += n
            if r < a.rounds - 1:
                log("等待 5 秒后开始下一局...")
                rec.pump(5.0)
    except KeyboardInterrupt:
        log("用户中断")
    except Exception as e:  # noqa: BLE001
        log("异常: %s" % e)
        log(traceback.format_exc()[:500])
    finally:
        rec.stop()

    log("")
    log("=" * 60)
    log("全部完成")
    log("  总局数: %d" % a.rounds)
    log("  总出招: %d 次" % total_clicks)
    if rec.enabled:
        s = rec.summary()
        log("  记录帧数: %d" % s["total"])
        log("  帧长分布: %s" % dict(s["by_len"].most_common(8)))
    log("  日志: %s" % LOG_PATH)
    log("=" * 60)
    log("")
    log("按回车关闭（30 秒后自动关闭）")
    try:
        import msvcrt
        end = time.time() + 30
        while time.time() < end:
            if msvcrt.kbhit():
                msvcrt.getch()
                break
            time.sleep(0.2)
    except Exception:  # noqa: BLE001
        time.sleep(30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
