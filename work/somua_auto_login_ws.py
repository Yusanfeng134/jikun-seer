# -*- coding: utf-8 -*-
"""在 Somua 原生登录窗口里全自动登录。

登录窗口 728x402 内的精确坐标（已验证）：
  米米号输入框  (455, 127)
  密码输入框    (455, 203)
  登录按钮      (455, 279)
  同意圆圈      (261, 350)

用法：
  python somua_auto_login.py                     # 只准备界面
  python somua_auto_login.py 919067599 密码      # 全自动登录
"""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import subprocess
import sys
import time

u = ctypes.windll.user32
g = ctypes.windll.gdi32
u.SetProcessDPIAware()

OUT = r"E:\seer研究室\work\somua_login"
SOMUA = r"C:\pktcap\seer_web\somua\somua\Somua.exe"


# ── SendInput ───────────────────────────────
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort),
                ("wParamH", ctypes.c_ushort)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT),
                ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", INPUT_UNION)]


def click(ax, ay):
    u.SetCursorPos(ax, ay)
    time.sleep(0.15)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.08)
    u.mouse_event(0x0004, 0, 0, 0, 0)


def type_char(ch):
    inp = INPUT()
    inp.type = 1
    inp.union.ki = KEYBDINPUT(0, ord(ch), 4, 0, None)
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(0.05)
    inp2 = INPUT()
    inp2.type = 1
    inp2.union.ki = KEYBDINPUT(0, ord(ch), 4 | 2, 0, None)
    u.SendInput(1, ctypes.byref(inp2), ctypes.sizeof(INPUT))
    time.sleep(0.04)


def type_text(text):
    for ch in text:
        type_char(ch)


def press_key(vk):
    inp = INPUT()
    inp.type = 1
    inp.union.ki = KEYBDINPUT(vk, 0, 0, 0, None)
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(0.05)
    inp2 = INPUT()
    inp2.type = 1
    inp2.union.ki = KEYBDINPUT(vk, 0, 2, 0, None)
    u.SendInput(1, ctypes.byref(inp2), ctypes.sizeof(INPUT))


# ── 窗口 ────────────────────────────────────
def find_login_win():
    found = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, cls, 256)
        if cls.value == "Tauri Window" and u.IsWindowVisible(h):
            r = wt.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            found.append({"hwnd": h, "title": b.value,
                          "rect": (r.left, r.top, r.right, r.bottom),
                          "size": (r.right - r.left, r.bottom - r.top)})
        return True

    u.EnumWindows(CB(cb), 0)
    for w in found:
        if "登录" in w["title"]:
            return w
    return None


def grab(x0, y0, w, hh, name):
    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD),
                    ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    hdc = u.GetDC(0)
    mem = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, hh)
    g.SelectObject(mem, bmp)
    g.BitBlt(mem, 0, 0, w, hh, hdc, x0, y0, 0x00CC0020)
    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth = w
    bi.biHeight = -hh
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * hh * 4)
    g.GetDIBits(mem, bmp, 0, hh, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(0, hdc)
    bmp_path = os.path.join(OUT, name + ".bmp")
    row = w * 4
    with open(bmp_path, "wb") as f:
        f.write(b"BM")
        f.write(struct.pack("<IHHI", 14 + 40 + row * hh, 0, 0, 54))
        f.write(struct.pack("<IiiHHIIiiII", 40, w, -hh, 1, 32, 0,
                            row * hh, 0, 0, 0, 0))
        f.write(buf.raw)
    from PIL import Image
    im = Image.open(bmp_path).convert("RGB")
    png = os.path.join(OUT, name + ".png")
    im.save(png, "PNG")
    return png


def main():
    os.makedirs(OUT, exist_ok=True)
    acc = sys.argv[1] if len(sys.argv) > 1 else None
    pwd = sys.argv[2] if len(sys.argv) > 2 else None

    w = find_login_win()
    if not w:
        print("找不到 Somua 登录窗口，尝试启动 Somua...")
        subprocess.Popen([SOMUA], cwd=os.path.dirname(SOMUA))
        time.sleep(6)
        w = find_login_win()
        if not w:
            print("❌ 仍找不到")
            return 1

    h = w["hwnd"]
    x0, y0, x1, y1 = w["rect"]
    W, H = x1 - x0, y1 - y0
    print("登录窗口: %dx%d @ (%d,%d)" % (W, H, x0, y0))

    u.SetForegroundWindow(h)
    time.sleep(0.8)

    # 1) 点同意圆圈
    print("① 勾选同意协议")
    click(x0 + 261, y0 + 350)
    time.sleep(0.8)

    # 2) 点米米号图标（如果在主页）
    p = grab(x0, y0, W, H, "s1_check")
    print("   当前界面: %s" % p)

    # 先检查是否已在账号登录页（有"账号登录"标题）
    from PIL import Image
    im = Image.open(p).convert("RGB")
    # 简单判断：如果窗口标题区域有变化
    # 直接用坐标点击米米号图标（如果在首页）
    # 但如果已经在账号登录页，点这个位置会点空
    # 我们截两张图对比判断

    print("② 尝试切到米米号登录")
    click(x0 + 500, y0 + 293)
    time.sleep(1.5)
    p2 = grab(x0, y0, W, H, "s2_mimi")
    print("   %s" % p2)

    # 3) 填表
    if acc and pwd:
        print("③ 填米米号: %s" % acc)
        click(x0 + 455, y0 + 127)
        time.sleep(0.4)
        type_text(acc)
        time.sleep(0.6)

        print("④ 填密码")
        click(x0 + 455, y0 + 203)
        time.sleep(0.4)
        type_text(pwd)
        time.sleep(0.6)

        p3 = grab(x0, y0, W, H, "s3_filled")
        print("   %s" % p3)

        print("⑤ 点击登录")
        click(x0 + 455, y0 + 279)
        time.sleep(3.0)

        p4 = grab(x0, y0, W, H, "s4_after_login")
        print("   %s" % p4)

        # 6) 可能弹出协议框
        print("⑥ 检查协议弹窗")
        for i in range(5):
            time.sleep(1.0)
            p5 = grab(x0, y0, W, H, "s5_popup_%d" % i)
            print("   %s" % p5)
            # 尝试点同意（弹窗通常在中间）
            if i == 2:
                click(x0 + W // 2 + 60, y0 + H // 2 + 40)
                time.sleep(1.5)

        p6 = grab(x0, y0, W, H, "s6_final")
        print("⑦ 最终: %s" % p6)

    else:
        print("\n未提供账号密码")
        print("现在请在 Somua 窗口里手动登录")
        print("登录后 token 会自动进入 Somua 内部")

    return 0


if __name__ == "__main__":
    sys.exit(main())
