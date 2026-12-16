"""UI 操作基础件：找游戏窗口、置前、截图、按窗口相对坐标点击。

为什么要它：用户希望"完全不手动打"。改写方案要求客户端自己发出 2405，
所以必须由工具去点技能按钮 —— 这一层就是"手"。

坐标约定：**相对游戏窗口的比例 (fx, fy)**，0~1。这样窗口移动/改分辨率都不影响。
点击用 SendInput 绝对坐标（虚拟桌面），配合 DPI 感知，避免缩放错位。

自测：
    python ui_click.py --list           # 窗口信息
    python ui_click.py --shot out.png   # 截图
    python ui_click.py --click 0.5 0.5  # 点窗口中心
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)      # 每显示器 DPI 感知
except Exception:                                        # noqa: BLE001
    pass

user32 = ctypes.windll.user32

GAME_TITLE_KEYWORD = "赛尔号"


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG),
                ("right", wt.LONG), ("bottom", wt.LONG)]


def find_game_window():
    hwnds = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _enum(hwnd, _param):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if GAME_TITLE_KEYWORD in buf.value:
                    hwnds.append((hwnd, buf.value))
        return True

    user32.EnumWindows(_enum, 0)
    return hwnds[0] if hwnds else (None, None)


def window_rect(hwnd):
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def focus(hwnd):
    """强制置前。SetForegroundWindow 在非前台进程调用时常被系统拒绝，
    这里用 AttachThreadInput 绕过该限制，并**验证是否真的成功**。"""
    kernel32 = ctypes.windll.kernel32
    user32.ShowWindow(hwnd, 9)          # SW_RESTORE
    time.sleep(0.15)
    if user32.GetForegroundWindow() == hwnd:
        return True

    fg = user32.GetForegroundWindow()
    tid_cur = kernel32.GetCurrentThreadId()
    tid_fg = user32.GetWindowThreadProcessId(fg, None)
    tid_tgt = user32.GetWindowThreadProcessId(hwnd, None)
    attached = []
    for tid in (tid_fg, tid_tgt):
        if tid and tid != tid_cur and user32.AttachThreadInput(tid_cur, tid, True):
            attached.append(tid)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for tid in attached:
            user32.AttachThreadInput(tid_cur, tid, False)
    time.sleep(0.25)
    return user32.GetForegroundWindow() == hwnd


def click_at(x, y):
    """虚拟桌面绝对坐标点击（SendInput，支持多显示器）。

    注意：必须用 VIRTUALDESK(0x4000) + 虚拟桌面范围归一化，
    否则坐标只会映射到主显示器，副屏上的窗口会点偏。
    """
    vx = user32.GetSystemMetrics(76)      # SM_XVIRTUALSCREEN
    vy = user32.GetSystemMetrics(77)      # SM_YVIRTUALSCREEN
    vw = user32.GetSystemMetrics(78)      # SM_CXVIRTUALSCREEN
    vh = user32.GetSystemMetrics(79)      # SM_CYVIRTUALSCREEN
    ax = int((x - vx) * 65535 / (vw - 1))
    ay = int((y - vy) * 65535 / (vh - 1))

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                    ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("mi", MOUSEINPUT)]

    def _send(flags):
        inp = INPUT(type=0, mi=MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                                          dwFlags=flags, time=0, dwExtraInfo=None))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    _OUR_LAST_TICK[0] = ctypes.windll.kernel32.GetTickCount()
    V = 0x4000                  # MOUSEEVENTF_VIRTUALDESK
    _send(0x0001 | 0x8000 | V)  # MOVE | ABSOLUTE | VIRTUALDESK
    time.sleep(0.12)            # 移动后停顿（太短游戏会忽略）
    _send(0x0002 | 0x8000 | V)  # LEFTDOWN
    time.sleep(0.15)            # 按下保持（实测 60ms 常不生效）
    _send(0x0004 | 0x8000 | V)  # LEFTUP


WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001


def client_point(hwnd, fx, fy):
    """窗口比例 -> 客户区坐标（用于 PostMessage）。"""
    l, t, w, h = window_rect(hwnd)
    pt = wt.POINT()
    pt.x = l + int(w * fx)
    pt.y = t + int(h * fy)
    user32.ScreenToClient(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def post_click(hwnd, fx, fy, double=False):
    """后台点击：向窗口投递鼠标消息（不移动物理鼠标）。返回 (ok, msg)。"""
    x, y = client_point(hwnd, fx, fy)
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    try:
        user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)
        time.sleep(0.02)
        user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
        time.sleep(0.05)
        user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
        if double:
            time.sleep(0.06)
            user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
            time.sleep(0.05)
            user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
        return True, "post_click client(%d,%d)" % (x, y)
    except Exception as e:                               # noqa: BLE001
        return False, "post_click 失败: %s" % e


_OUR_LAST_TICK = [0]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def user_idle_seconds():
    """距离用户最后一次鼠标/键盘操作过了多少秒（用于避免打断用户）。"""
    try:
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(li)):
            return 999.0
        now = ctypes.windll.kernel32.GetTickCount()
        return max(0.0, (now - li.dwTime) / 1000.0)
    except Exception:                                    # noqa: BLE001
        return 999.0


def _last_input_tick():
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return li.dwTime


def _input_is_ours(window_ms=350):
    """最后一条输入是否我们自己注入的（避免自己把自己拦住）。"""
    return abs(_last_input_tick() - _OUR_LAST_TICK[0]) <= window_ms


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def click_frac_restore(fx, fy, idle_min=1.2):
    """点击并把鼠标还回原位；用户正在操作时直接放弃（返回 False, 原因）。"""
    hwnd, _title = find_game_window()
    if not hwnd:
        return False, "找不到游戏窗口"
    if not focus(hwnd):
        return False, "游戏窗口置前失败"
    if user_idle_seconds() < idle_min and not _input_is_ours():
        return False, "用户正在操作，跳过本次点击"
    sx, sy = cursor_pos()
    l, t, w, h = window_rect(hwnd)
    try:
        click_at(l + int(w * fx), t + int(h * fy))
        return True, "click(restore) (%.3f,%.3f)" % (fx, fy)
    finally:
        # 立即还原光标，避免影响用户
        user32.SetCursorPos(int(sx), int(sy))


def click_frac_bg(fx, fy, double=False):
    """后台点击入口：找到窗口 -> 投递消息（不置前、不动鼠标）。"""
    hwnd, _title = find_game_window()
    if not hwnd:
        return False, "找不到游戏窗口"
    if user32.IsIconic(hwnd):
        return False, "游戏窗口已最小化"
    return post_click(hwnd, fx, fy, double=double)


def cursor_inside_game():
    """物理鼠标当前是否在游戏窗口内（用于决定能否安全降级 SendInput）。"""
    hwnd, _ = find_game_window()
    if not hwnd:
        return False
    l, t, w, h = window_rect(hwnd)
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return l <= pt.x <= l + w and t <= pt.y <= t + h


def click_frac(fx, fy):
    hwnd, _title = find_game_window()
    if not hwnd:
        return False, "找不到游戏窗口"
    l, t, w, h = window_rect(hwnd)
    if not focus(hwnd):
        return False, "游戏窗口置前失败（可能被其它窗口占用）"
    x, y = l + int(w * fx), t + int(h * fy)
    click_at(x, y)
    return True, "clicked (%.3f, %.3f) -> screen(%d, %d)" % (fx, fy, x, y)


def shot(path):
    from PIL import ImageGrab  # 仅用于截图
    hwnd, _ = find_game_window()
    if not hwnd:
        return False, "找不到游戏窗口"
    l, t, w, h = window_rect(hwnd)
    if not focus(hwnd):
        return False, "游戏窗口置前失败"
    time.sleep(0.2)
    img = ImageGrab.grab(bbox=(l, t, l + w, t + h))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img.save(path)
    return True, "%s (%dx%d)" % (path, img.width, img.height)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--shot", default="")
    ap.add_argument("--click", nargs=2, type=float, default=None)
    ap.add_argument("--bg-click", nargs=2, type=float, default=None,
                    help="后台点击（PostMessage，Unity 可能无效）")
    ap.add_argument("--click-restore", nargs=2, type=float, default=None,
                    help="点击后还原光标（会短暂移动鼠标）")
    args = ap.parse_args(argv)

    hwnd, title = find_game_window()
    if args.list or (not args.shot and not args.click):
        print("窗口:", hwnd, title)
        if hwnd:
            print("  rect:", window_rect(hwnd))
        return 0
    if args.shot:
        ok, msg = shot(args.shot)
        print("OK" if ok else "FAIL", msg)
        return 0 if ok else 1
    if args.click_restore:
        ok, msg = click_frac_restore(*args.click_restore)
        print("OK" if ok else "FAIL", msg, "| 光标:", cursor_pos())
        return 0 if ok else 1
    if args.bg_click:
        ok, msg = click_frac_bg(*args.bg_click)
        print("OK" if ok else "FAIL", msg)
        return 0 if ok else 1
    if args.click:
        ok, msg = click_frac(*args.click)
        print("OK" if ok else "FAIL", msg)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
