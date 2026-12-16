# -*- coding: utf-8 -*-
"""视觉采集工具（前期数据采集，不含任何点击/输入自动化）。

用途：在官方客户端手动操作时，用快捷键把当前游戏窗口截图保存，
为后续“视觉驱动/官方客户端辅助”积累 UI 数据集。

用法：
  python vision_capture.py --out vision_dataset
  python vision_capture.py --fullscreen
  python vision_capture.py --once

快捷键（全局，游戏在前台也能触发）：
  1-9     选择当前画面标签（控制台会打印）
  F9      保存当前窗口截图
  F10     开关自动截图（默认每 3 秒）
  F12     临时切换：窗口 / 全屏
  ESC     退出

输出：
  vision_dataset/YYYYMMDD/<state>/<时间>_<宽>x<高>.png
  vision_dataset/manifest.jsonl
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import time

try:
    from PIL import ImageGrab
except Exception as e:  # noqa: BLE001
    raise SystemExit("需要 Pillow：pip install pillow（%s）" % e)

try:
    import psutil
except Exception:  # noqa: BLE001
    psutil = None

user32 = ctypes.windll.user32

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:  # noqa: BLE001
    try:
        user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass

STATES = [
    ("1", "lobby", "大厅/主界面"),
    ("2", "peak_panel", "巅峰面板/入口"),
    ("3", "match_queue", "匹配中/等待对手"),
    ("4", "bp_ban", "BP 禁选阶段"),
    ("5", "bp_pick", "BP 选人阶段"),
    ("6", "battle_3v3", "3v3 战斗界面"),
    ("7", "battle_6v6", "6v6 战斗界面"),
    ("8", "settle_result", "结算/胜负画面"),
    ("9", "popup_error", "弹窗/异常/系统消息"),
    ("0", "other", "其他"),
]
STATE_BY_KEY = {k: s for k, s, _ in STATES}
STATE_DESC = {s: d for _, s, d in STATES}
KEY_STATE = {int(k, 16): s for k, s, _ in STATES}

VK = {
    "esc": 0x1B, "f9": 0x78, "f10": 0x79, "f12": 0x7B,
}


def _down(vk):
    return (user32.GetAsyncKeyState(vk) & 0x8000) != 0


class Capture:
    def __init__(self, out="vision_dataset", fullscreen=False, interval=3.0):
        self.out = os.path.abspath(out)
        self.fullscreen = bool(fullscreen)
        self.interval = max(0.5, float(interval))
        self.state = "lobby"
        self.auto = False
        self.running = True
        self.last_auto = 0.0
        self.last_keys = {}
        os.makedirs(self.out, exist_ok=True)
        self.manifest = os.path.join(self.out, "manifest.jsonl")

    # ---------- 窗口信息 ----------
    def _proc_name(self, hwnd):
        if psutil is None:
            return ""
        try:
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return psutil.Process(pid.value).name()
        except Exception:  # noqa: BLE001
            return ""

    def _foreground(self):
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        title_buf = ctypes.create_unicode_buffer(256)
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetWindowTextW(hwnd, title_buf, 256)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        client = wt.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(client))
        pt = wt.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        return {
            "hwnd": int(hwnd),
            "title": title_buf.value,
            "class": cls_buf.value,
            "proc": self._proc_name(hwnd),
            "window_bbox": [int(rect.left), int(rect.top),
                            int(rect.right), int(rect.bottom)],
            "client_bbox": [int(pt.x), int(pt.y),
                            int(pt.x + client.right), int(pt.y + client.bottom)],
            "screen": [int(sw), int(sh)],
        }

    # ---------- 截图 ----------
    def capture(self, state=None, fullscreen=None, note=""):
        state = state or self.state
        full = self.fullscreen if fullscreen is None else bool(fullscreen)
        info = self._foreground()
        if not info:
            print("[capture] 没有前台窗口，跳过")
            return None
        try:
            if full:
                bbox = [0, 0, info["screen"][0], info["screen"][1]]
                img = ImageGrab.grab(bbox=bbox, all_screens=True)
            else:
                bbox = info["client_bbox"]
                if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                    bbox = info["window_bbox"]
                img = ImageGrab.grab(bbox=tuple(bbox), all_screens=True)
        except Exception as e:  # noqa: BLE001
            print("[capture] 截图失败：%r" % (e,))
            return None
        w, h = img.size
        day = time.strftime("%Y%m%d")
        d = os.path.join(self.out, day, state)
        os.makedirs(d, exist_ok=True)
        ts = time.strftime("%H%M%S")
        ms = int((time.time() % 1) * 1000)
        fn = "%s_%03d_%dx%d%s.png" % (
            ts, ms, w, h, "_full" if full else "")
        path = os.path.join(d, fn)
        try:
            img.save(path, optimize=True)
        except Exception as e:  # noqa: BLE001
            print("[capture] 保存失败：%r" % (e,))
            return None
        rec = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "state": state,
            "state_desc": STATE_DESC.get(state, ""),
            "file": os.path.relpath(path, self.out).replace("\\", "/"),
            "mode": "fullscreen" if full else "client",
            "size": [w, h],
            "window": info["title"],
            "class": info["class"],
            "proc": info["proc"],
            "screen": info["screen"],
            "note": note,
        }
        try:
            with open(self.manifest, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
        print("[capture] %s -> %s (%dx%d) [%s]" % (
            rec["ts"], rec["file"], w, h, state))
        return rec

    # ---------- 热键 ----------
    def _hit(self, name, vk):
        now = _down(vk)
        prev = self.last_keys.get(name, False)
        self.last_keys[name] = now
        return now and not prev

    def run(self):
        print("=" * 62)
        print("视觉采集工具：只截图，不点击、不注入、不改协议")
        print("输出：%s" % self.out)
        print("1-9 选择标签：")
        for k, s, desc in STATES:
            print("  %s = %-13s %s" % (k, s, desc))
        print("F9 截图 | F10 自动截图(%.1fs) | F12 全屏/窗口 | ESC 退出" % self.interval)
        print("提示：先把官方客户端切到前台，再按 F9。")
        print("=" * 62)
        while self.running:
            for name, vk in VK.items():
                if not self._hit(name, vk):
                    continue
                if name == "esc":
                    self.running = False
                elif name == "f9":
                    self.capture()
                elif name == "f10":
                    self.auto = not self.auto
                    print("[auto] %s" % ("开启" if self.auto else "关闭"))
                elif name == "f12":
                    self.fullscreen = not self.fullscreen
                    print("[mode] %s" % ("全屏" if self.fullscreen else "窗口"))
            for vk, st in KEY_STATE.items():
                if self._hit("state_%d" % vk, vk):
                    self.state = st
                    print("[state] %s（%s）" % (st, STATE_DESC.get(st, "")))
            if self.auto and time.time() - self.last_auto >= self.interval:
                self.capture()
                self.last_auto = time.time()
            time.sleep(0.05)
        print("[exit] 共保存到 %s" % self.out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="vision_dataset")
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--state", default="lobby")
    ap.add_argument("--once", action="store_true", help="截一张就退出（测试用）")
    args = ap.parse_args()
    cap = Capture(args.out, args.fullscreen, args.interval)
    if args.state in STATE_DESC:
        cap.state = args.state
    if args.once:
        cap.capture(note="once-test")
        return
    cap.run()


if __name__ == "__main__":
    main()
