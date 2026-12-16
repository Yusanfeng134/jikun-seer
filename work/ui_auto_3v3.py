# -*- coding: utf-8 -*-
"""Flash 版赛尔号 3v3 全自动对战 v2 —— 基于实测修正的坐标系统。

【关键修正】
  旧版用 GetWindowRect (1830x996) 算比例坐标 → 点击全部偏移
  新版用 GetClientRect (1821x922) + 客户区原点 → 精确

【实测坐标基准】
  客户区: 1821x922 @ 屏幕 (1020, 651)
  游戏 Flash 区在客户区左侧，右侧是雷小伊面板
  
  底部按钮栏 y ≈ 843/922 = 0.914（客户区相对）
    VIP    x=60    指引 x=230   好友 x=326   聊天 x=431
    邮箱   x=517   星际地图 x=651  物品 x=767
    基地   x=863   养成 x=968   精灵 x=1064  商城 x=1188

【工作流程】
  1. 检测当前界面（主界面/休闲模式/BP/战斗）
  2. 主界面 → 点"星际地图"或直接进休闲模式
  3. 休闲模式 → 点 3V3
  4. BP 界面 → 禁选对手 + 选我方
  5. 战斗 → 循环出招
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
g = ctypes.windll.gdi32
u.SetProcessDPIAware()

LOG_PATH = r"C:\pktcap\production_3v3.log"
SHOT_DIR = r"C:\pktcap\prod_shots"

# ── 客户区相对坐标（0..1）
COORD = {
    # 底部按钮栏（客户区 y=0.914）
    "btn_guide":     (230 / 1821, 843 / 922),
    "btn_map":       (651 / 1821, 843 / 922),
    "btn_pet":       (1064 / 1821, 843 / 922),
    "btn_shop":      (1188 / 1821, 843 / 922),
    # 3V3 卡片（休闲模式界面，待标定）
    "btn_3v3":       (0.365, 0.660),
    # BP 界面
    "opp_cols":      [0.560, 0.645, 0.730, 0.815],
    "my_cols":       [0.090, 0.175, 0.260, 0.345],
    "pick_row":      0.470,
    # 战斗界面
    "btn_battle":    (0.740, 0.880),
    "skill_1":       (0.180, 0.930),
    "skill_2":       (0.320, 0.930),
    "skill_3":       (0.460, 0.930),
    "skill_4":       (0.600, 0.930),
}
SKILLS = [COORD["skill_1"], COORD["skill_2"],
          COORD["skill_3"], COORD["skill_4"]]


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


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


def client_rect(hwnd):
    cr = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wt.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    return cr.right, cr.bottom, pt.x, pt.y


def grab(hwnd):
    """截取客户区 -> (bytes, w, h)"""
    CW, CH, OX, OY = client_rect(hwnd)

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
    bmp = g.CreateCompatibleBitmap(hdc, CW, CH)
    g.SelectObject(mem, bmp)
    g.BitBlt(mem, 0, 0, CW, CH, hdc, OX, OY, 0x00CC0020)
    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth = CW
    bi.biHeight = -CH
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = ctypes.create_string_buffer(CW * CH * 4)
    g.GetDIBits(mem, bmp, 0, CH, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(0, hdc)
    return buf.raw, CW, CH


def save_shot(hwnd, name):
    os.makedirs(SHOT_DIR, exist_ok=True)
    raw, W, H = grab(hwnd)
    bmp = os.path.join(SHOT_DIR, name + ".bmp")
    row = W * 4
    with open(bmp, "wb") as f:
        f.write(b"BM")
        f.write(struct.pack("<IHHI", 14 + 40 + row * H, 0, 0, 54))
        f.write(struct.pack("<IiiHHIIiiII", 40, W, -H, 1, 32, 0,
                            row * H, 0, 0, 0, 0))
        f.write(raw)
    try:
        from PIL import Image
        im = Image.open(bmp).convert("RGB")
        png = os.path.join(SHOT_DIR, name + ".png")
        im.save(png, "PNG")
        return png
    except Exception:  # noqa: BLE001
        return bmp


def click(client_frac):
    """在客户区相对坐标点击"""
    CW, CH, OX, OY = client_rect(HWND[0])
    fx, fy = client_frac
    ax = OX + int(CW * fx)
    ay = OY + int(CH * fy)
    u.SetCursorPos(ax, ay)
    time.sleep(0.12)
    u.mouse_event(0x0001, 0, 0, 0, 0)
    time.sleep(0.08)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.10)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.10)


def esc():
    u.keybd_event(0x1B, 0, 0, 0)
    time.sleep(0.05)
    u.keybd_event(0x1B, 0, 2, 0)
    time.sleep(0.4)


HWND = [None]


# ── 界面检测（用像素特征判断）
def detect_screen(hwnd):
    """返回界面类型"""
    raw, W, H = grab(hwnd)
    try:
        from PIL import Image
        im = Image.frombytes("RGBA", (W, H), raw,
                             "raw", "BGRA")
        px = im.load()
    except Exception:  # noqa: BLE001
        return "unknown"

    def px_at(fx, fy):
        x = int(W * fx)
        y = int(H * fy)
        if 0 <= x < W and 0 <= y < H:
            r, gg, b, _a = px[x, y]
            return r, gg, b
        return 0, 0, 0

    def is_orange(c):
        r, gg, b = c
        return r > 200 and 90 < gg < 200 and b < 130

    def is_bright(c):
        r, gg, b = c
        return r > 120 or gg > 140 or b > 170

    # 底部中央"星际地图"区域是否有亮色（主界面特征）
    c = px_at(651 / 1821, 843 / 922)
    if is_bright(c):
        return "main"

    # 检查是否有 BP 界面的左右分栏（中间暗区）
    c_mid = px_at(0.5, 0.3)
    if c_mid[0] < 60 and c_mid[1] < 60 and c_mid[2] < 90:
        return "bp_or_battle"

    return "unknown"


def main():
    ap = argparse.ArgumentParser(
        description="Flash 版赛尔号 3v3 全自动（v2 客户区坐标）")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--dry", action="store_true",
                    help="只检测不点击")
    a = ap.parse_args()

    log("=" * 60)
    log("Flash 3v3 全自动 v2")
    log("=" * 60)

    hwnd, title = find_window()
    if not hwnd:
        log("❌ 找不到雷小伊窗口")
        return 1
    HWND[0] = hwnd

    CW, CH, OX, OY = client_rect(hwnd)
    log("✅ 窗口: %r" % title)
    log("   客户区: %dx%d @ (%d,%d)" % (CW, CH, OX, OY))

    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)
    time.sleep(0.8)

    # 截当前界面
    p = save_shot(hwnd, "00_current")
    log("📸 当前界面: %s" % p)

    scr = detect_screen(hwnd)
    log("🔍 检测到界面: %s" % scr)

    if a.dry:
        log("（dry 模式，不执行点击）")
        return 0

    log("")
    log("⚠️ 本版本需要先手动进入「休闲模式」再点 3V3")
    log("   如需全自动，需要标定 3V3 卡片坐标")
    log("")
    log("按回车开始流程，或 Ctrl+C 退出")
    try:
        input()
    except Exception:  # noqa: BLE001
        time.sleep(1)

    total = 0
    for r in range(a.rounds):
        log("")
        log("═" * 60)
        log("第 %d/%d 局" % (r + 1, a.rounds))
        log("═" * 60)

        # 1) 点 3V3
        log("① 点击 3V3 卡片")
        click(COORD["btn_3v3"])
        time.sleep(3.0)
        log("   %s" % save_shot(hwnd, "01_after_3v3"))

        # 2) BP
        log("② BP 禁选对手")
        for i, c in enumerate(COORD["opp_cols"][:3]):
            click((c, COORD["pick_row"]))
            time.sleep(0.4)
        time.sleep(0.5)
        log("   %s" % save_shot(hwnd, "02_after_ban"))

        log("③ 选我方精灵")
        for c in COORD["my_cols"][:3]:
            click((c, COORD["pick_row"]))
            time.sleep(0.4)
        time.sleep(1.0)
        log("   %s" % save_shot(hwnd, "03_after_pick"))

        # 3) 战斗
        log("④ 自动出招")
        t0 = time.time()
        n = 0
        while time.time() - t0 < 240:
            click(COORD["btn_battle"])
            time.sleep(0.2)
            click(SKILLS[n % 4])
            n += 1
            time.sleep(0.5)
            if n % 20 == 0:
                log("  出招 %d 次" % n)
            if n > 30 and time.time() - t0 > 120:
                log("  超时结束")
                break
        total += n
        log("本局出招 %d 次" % n)

    log("")
    log("全部完成，总出招 %d 次" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
