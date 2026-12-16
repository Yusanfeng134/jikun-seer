# -*- coding: utf-8 -*-
"""客户端 UI 主题（暗色/浅色）+ DPI + 通用控件工厂。

所有界面颜色/字体从这里取，切换主题后重启界面即可生效。
"""
import ctypes
import os
import sys
import tkinter as tk
from tkinter import ttk

FONT = "Microsoft YaHei UI"
MONO = "Consolas"

DARK = dict(
    name="dark",
    bg="#0B0E14", bg2="#070A0F", card="#0F1420", card2="#151C2A",
    border="#1D2634", border2="#26344D", text="#E6EBF2", sub="#9AA5B5",
    muted="#667085", accent="#4F8CFF", accent2="#7C5CFF", ok="#2ECC8F",
    warn="#FFB020", danger="#FF5C5C", gold="#FFD166",
    logbg="#0B0D12", logfg="#C9D2E0", hpbarbg="#1B2433",
)
LIGHT = dict(
    name="light",
    bg="#F3F5F9", bg2="#E9EDF5", card="#FFFFFF", card2="#F0F3F9",
    border="#D8DFEA", border2="#BFCBE0", text="#1B2436", sub="#5B6980",
    muted="#8A97AB", accent="#2F6FE4", accent2="#6A4CF0", ok="#12A46B",
    warn="#C77C00", danger="#D93B3B", gold="#B8860B",
    logbg="#F7F9FC", logfg="#2A3346", hpbarbg="#E3E9F3",
)


def get(name="dark"):
    return LIGHT if str(name or "").lower() == "light" else DARK


def enable_dpi():
    """Windows 高分屏适配（在创建 Tk 之前调用）。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:                      # noqa: BLE001
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:                      # noqa: BLE001
        pass


def scale_of(root):
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except Exception:                      # noqa: BLE001
        return 1.0


def font(size=10, bold=False, mono=False):
    fam = MONO if mono else FONT
    return (fam, size, "bold") if bold else (fam, size)


def apply_ttk(root, pal, scale=1.0):
    s = ttk.Style()
    try:
        s.theme_use("clam")
    except Exception:                      # noqa: BLE001
        pass
    fs = max(8, int(round(9 * scale)))
    row = max(22, int(round(26 * scale)))
    s.configure("TCombobox", fieldbackground=pal["card2"], background=pal["card2"],
                foreground=pal["text"], arrowcolor=pal["sub"],
                bordercolor=pal["border"], lightcolor=pal["card2"],
                darkcolor=pal["card2"], padding=6)
    s.map("TCombobox",
          fieldbackground=[("readonly", pal["card2"])],
          foreground=[("readonly", pal["text"])],
          selectbackground=[("readonly", pal["card2"])],
          selectforeground=[("readonly", pal["text"])],
          bordercolor=[("focus", pal["accent"])])
    for _tv in ("App.Treeview", "Dark.Treeview"):
        s.configure(_tv, background=pal["card"], fieldbackground=pal["card"],
                    foreground=pal["text"], borderwidth=0, rowheight=row,
                    font=(FONT, fs))
        s.configure("%s.Heading" % _tv, background=pal["card2"],
                    foreground=pal["sub"], relief="flat", borderwidth=0,
                    font=(FONT, fs, "bold"), padding=6)
        s.map(_tv, background=[("selected", pal["border2"])],
              foreground=[("selected", pal["text"])])
        s.map("%s.Heading" % _tv, background=[("active", pal["card2"])])
    s.configure("App.Vertical.TScrollbar", background=pal["card2"],
                troughcolor=pal["bg"], bordercolor=pal["bg"],
                arrowcolor=pal["sub"], width=max(8, int(10 * scale)))
    s.configure("App.Horizontal.TScrollbar", background=pal["card2"],
                troughcolor=pal["bg"], bordercolor=pal["bg"],
                arrowcolor=pal["sub"])
    return s


def button(parent, text, cmd, kind="ghost", pal=None, size=10, padx=14,
           pady=6, width=None, bold=True):
    """扁平圆角风格按钮（tk.Button 近似）。"""
    pal = pal or DARK
    table = {
        "primary": (pal["accent"], "#FFFFFF", "#3D74D8"),
        "ok": ("#17352A", pal["ok"], "#1E4434"),
        "danger": ("#3A1F24", "#FF8A8A", "#4A2830"),
        "warn": ("#3A2E18", pal["warn"], "#4A3A1E"),
        "ghost": (pal["card2"], pal["text"], pal["border2"]),
        "sub": (pal["card"], pal["sub"], pal["card2"]),
    }
    if pal.get("name") == "light":
        table["ok"] = ("#E6F8F0", pal["ok"], "#D2F2E3")
        table["danger"] = ("#FDECEC", pal["danger"], "#FAD7D7")
        table["warn"] = ("#FBF3E2", pal["warn"], "#F6E6C6")
        table["ghost"] = (pal["card2"], pal["text"], pal["border"])
    bg, fg, hover = table.get(kind, table["ghost"])
    kw = dict(text=text, command=cmd, bg=bg, fg=fg, activebackground=hover,
              activeforeground=fg, relief=tk.FLAT, bd=0, highlightthickness=0,
              cursor="hand2", padx=padx, pady=pady,
              font=(FONT, size, "bold") if bold else (FONT, size))
    if width is not None:
        kw["width"] = width
    b = tk.Button(parent, **kw)

    def _enter(_e):
        try:
            if str(b["state"]) != "disabled":
                b.config(bg=hover)
        except Exception:                  # noqa: BLE001
            pass

    def _leave(_e):
        try:
            if str(b["state"]) != "disabled":
                b.config(bg=bg)
        except Exception:                  # noqa: BLE001
            pass

    b.bind("<Enter>", _enter)
    b.bind("<Leave>", _leave)
    return b


def card(parent, pal, title="", pad=(14, 12), fill=tk.X, expand=False,
         side=None, pady=(0, 10), padx=0):
    """带标题的卡片容器；返回 (body, head)。"""
    outer = tk.Frame(parent, bg=pal["card"], highlightthickness=1,
                     highlightbackground=pal["border"])
    if side:
        outer.pack(side=side, fill=fill, expand=expand,
                   padx=(padx if not isinstance(padx, tuple) else padx[0],
                         padx if not isinstance(padx, tuple) else padx[1]),
                   pady=pady)
    else:
        outer.pack(fill=fill, expand=expand, padx=padx, pady=pady)
    head = tk.Frame(outer, bg=pal["card"])
    head.pack(fill=tk.X, padx=pad[0], pady=(pad[1] - 4, 2))
    if title:
        tk.Frame(head, bg=pal["accent"], width=3, height=14).pack(
            side=tk.LEFT, padx=(0, 8), pady=1)
        tk.Label(head, text=title, bg=pal["card"], fg=pal["text"],
                 anchor="w", font=font(10, True)).pack(side=tk.LEFT)
    body = tk.Frame(outer, bg=pal["card"])
    body.pack(fill=tk.BOTH, expand=True, padx=pad[0], pady=(0, pad[1] - 6))
    return body, head


def hline(parent, pal, pady=(6, 6)):
    tk.Frame(parent, bg=pal["border"], height=1).pack(fill=tk.X, pady=pady)


class Segmented(tk.Frame):
    """胶囊分段 Tab（替代 ttk.Notebook，保持 add/select 接口）。"""

    def __init__(self, parent, pal, **kw):
        super().__init__(parent, bg=pal["bg"], **kw)
        self.pal = pal
        self.buttons = []
        self.frames = []
        self.current = -1
        bar = tk.Frame(self, bg=pal["card2"], highlightthickness=1,
                       highlightbackground=pal["border"])
        bar.pack(fill=tk.X, pady=(0, 8))
        self._bar = bar
        self._cont = tk.Frame(self, bg=pal["bg"])
        self._cont.pack(fill=tk.BOTH, expand=True)

    def add(self, frame, text):
        idx = len(self.buttons)
        b = tk.Button(self._bar, text=text, bd=0, relief=tk.FLAT,
                      bg=self.pal["card2"], fg=self.pal["sub"],
                      activebackground=self.pal["card"],
                      activeforeground=self.pal["text"],
                      padx=16, pady=5, cursor="hand2",
                      font=(FONT, 10, "bold"),
                      command=lambda: self.select(idx))
        b.pack(side=tk.LEFT, padx=(8 if idx == 0 else 2, 2), pady=5)
        self.buttons.append(b)
        frame.master = self._cont
        self.frames.append(frame)
        if idx == 0:
            self.select(0)
        return frame

    def select(self, idx):
        if not (0 <= idx < len(self.frames)):
            return
        self.current = idx
        for j, b in enumerate(self.buttons):
            b.config(bg=self.pal["card"] if j == idx else self.pal["card2"],
                     fg=self.pal["text"] if j == idx else self.pal["sub"])
        for j, f in enumerate(self.frames):
            try:
                if j == idx:
                    f.pack(fill=tk.BOTH, expand=True)
                else:
                    f.pack_forget()
            except Exception:              # noqa: BLE001
                pass

    # 兼容 ttk.Notebook 的常用调用
    def bind(self, *a, **k):
        return super().bind(*a, **k)


def stat_card(parent, pal, title, accent=None):
    """统计卡：返回 (card_frame, value_label, sub_label)。"""
    outer = tk.Frame(parent, bg=pal["card"], highlightthickness=1,
                     highlightbackground=pal["border"])
    tk.Frame(outer, bg=accent or pal["accent"], width=3).pack(side=tk.LEFT,
                                                             fill=tk.Y)
    body = tk.Frame(outer, bg=pal["card"])
    body.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=12, pady=6)
    tk.Label(body, text=title, bg=pal["card"], fg=pal["sub"],
             anchor="w", font=font(9)).pack(fill=tk.X)
    val = tk.Label(body, text="--", bg=pal["card"], fg=accent or pal["text"],
                   anchor="w", justify="left", font=(FONT, 14, "bold"))
    val.pack(fill=tk.X)
    sub = tk.Label(body, text="", bg=pal["card"], fg=pal["muted"],
                   anchor="w", justify="left", font=font(9))
    sub.pack(fill=tk.X, pady=(2, 0))
    return outer, val, sub
