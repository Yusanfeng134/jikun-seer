# -*- coding: utf-8 -*-
"""自研 Flash 协议客户端 - 图形界面（双击运行）

功能：
  - 选择账号（默认 918384667，可输入其他 uid）
  - 选择模式：3v3（排位）/ 6v6 狂野
  - 开始/停止；实时显示协议日志
  - 内置防禁赛参数：每小时≤3次、异常走正常退出、慢会话不硬登
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, scrolledtext, simpledialog, ttk

try:
    import token_import as TI
except Exception:  # noqa: BLE001
    TI = None
try:
    import invite_check as IC
except Exception:  # noqa: BLE001
    IC = None
try:
    import promo as PROMO
except Exception:  # noqa: BLE001
    PROMO = None
try:
    import promo_stats as PSTATS
except Exception:  # noqa: BLE001
    PSTATS = None
try:
    import env_check as ECHECK
except Exception:  # noqa: BLE001
    ECHECK = None
try:
    from PIL import Image, ImageTk
except Exception:  # noqa: BLE001
    Image = None
    ImageTk = None

import client_paths as _CP
import ui_theme as _UIT
try:
    import onboarding as _OB
except Exception:  # noqa: BLE001
    _OB = None
WORK = _CP.WORK
PY = r"C:\py312\python.exe"
BOT = os.path.join(WORK, "flash_bot.py")
SETTINGS = os.path.join(WORK, "client_settings.json")
_DEFAULT_SETTINGS = {"max_per_hour": 12, "min_gap": 60, "rounds": 2,
                     "speed_preset": "标准", "inter_game_delay": 8,
                     "daily_max_matches": 30, "lineup_mode": "auto", "lineups": {},
                     "pre_heal": True, "bp_v2": True, "matchup_switch": True, "continuous": True,
                     "human_pace_min": 5, "human_pace_max": 20,
                     "restart_tries": 3, "surrender_after_rounds": 0,
                     "match_total_sec": 180, "auto_update_silent": False, "skip_version": ""}
RATE = os.path.join(WORK, "peak_rate.json")
ROSTER_FILE = os.path.join(WORK, "roster_cache.json")
DAEMON = os.path.join(WORK, "session_daemon.py")


def _resolve_log_upload(cfg):
    """v1.9.21: 日志默认全部收集上传；忽略旧配置里的 off/空值，始终回落到内置地址。"""
    u = str((cfg or {}).get("log_upload_url") or "").strip()
    if not u or u.lower() in ("off", "0", "none", "关闭"):
        u = str(getattr(_CP, "LOG_UPLOAD_URL", "") or "").strip()
    return u


def _logo_file():
    """查找打包/源码环境下的 logo.png。"""
    cands = []
    try:
        a = getattr(_CP, "ASSETS", "")
        if a:
            cands.append(os.path.join(a, "logo.png"))
    except Exception:                      # noqa: BLE001
        pass
    cands.append(os.path.join(WORK, "logo.png"))
    try:
        d = getattr(_CP, "DATA", "")
        if d:
            cands.append(os.path.join(d, "assets", "logo.png"))
    except Exception:                      # noqa: BLE001
        pass
    for p in cands:
        try:
            if p and os.path.isfile(p):
                return p
        except Exception:                  # noqa: BLE001
            continue
    return ""


def _logo_photo(size, radius=None):
    """生成圆角 Logo 的 PhotoImage（需 PIL，失败返回 None）。"""
    try:
        if Image is None or ImageTk is None:
            return None
        fp = _logo_file()
        if not fp:
            return None
        im = Image.open(fp).convert("RGBA").resize((size, size), Image.LANCZOS)
        if radius:
            from PIL import ImageDraw
            mask = Image.new("L", (size, size), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, size - 1, size - 1), radius=radius, fill=255)
            im.putalpha(mask)
        return ImageTk.PhotoImage(im)
    except Exception:                      # noqa: BLE001
        return None


def _load_accounts():
    """从本机官方启动器缓存（LevelDB）读取已导入的米米号。"""
    out = []
    try:
        import token_import as _TI
        _toks = _TI.scan_tokens() or {}
        for _uid, _e in sorted(_toks.items(),
                               key=lambda kv: -(kv[1].get("expire_dat") or 0)):
            try:
                _exp = time.strftime("%m-%d %H:%M",
                                     time.localtime((_e.get("expire_dat") or 0) / 1000))
            except Exception:  # noqa: BLE001
                _exp = ""
            out.append(("%s（凭据 %s）" % (_uid, _exp) if _exp else str(_uid), _uid))
    except Exception:  # noqa: BLE001
        out = []
    if not out:
        out = [("（未检测到登录凭据，请先用官方启动器登录一次）", 0)]
    return out


ACCOUNTS = _load_accounts()
try:
    from feedback_client import CATEGORIES as _FB_CATS
except Exception:                      # noqa: BLE001
    _FB_CATS = ("卡住/不动", "断线/掉线", "匹配失败", "识别错误", "封号/限制", "其他")

MODES = [
    ("3v3 排位（11:00-23:00）", 1, 1),
    ("6v6 狂野（周间 20:00-23:30）", 2, 2),
]


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.reader = None
        self.close_pending = False
        self.stop_file = None
        self._pet_names = {}
        self._move_names = {}
        self._pet_imgs = {}
        self._avatar_refs = {}
        self._hist_recs = []
        self.daemon_proc = None
        self.daemon_reader = None
        self.login_state = "offline"
        self.login_uid = 0
        self.login_info_text = ""
        try:
            import battle_policy as _BPl
            _pol = _BPl.get_policy()
            self._pet_names = {int(k): (v.get("name") or "")
                               for k, v in (_pol.monsters or {}).items()}
            self._move_names = {int(k): (v.get("name") or "")
                                for k, v in (_pol.moves or {}).items()}
        except Exception:  # noqa: BLE001
            pass
        # ---------- 主题 ----------
        try:
            _cfgt = self._load_cfg()
        except Exception:  # noqa: BLE001
            _cfgt = {}
        self.theme_name = str(_cfgt.get("theme") or "dark")
        self.PAL = _UIT.get(self.theme_name)
        BG, CARD, CARD2 = self.PAL["bg"], self.PAL["card"], self.PAL["card2"]
        BORDER, TEXT, SUB = (self.PAL["border"], self.PAL["text"],
                             self.PAL["sub"])
        ACCENT, OK, WARN, DANGER = (self.PAL["accent"], self.PAL["ok"],
                                    self.PAL["warn"], self.PAL["danger"])
        GOLD, MUTED = self.PAL["gold"], self.PAL["muted"]
        _UIT.apply_ttk(root, self.PAL, _UIT.scale_of(root))

        def _card(parent, title, fill=tk.X, expand=False, pady=(0, 6)):
            return _UIT.card(parent, self.PAL, title, fill=fill,
                             expand=expand, pady=pady, padx=0)

        def _btn(parent, text, cmd, kind="ghost", width=None, font_size=10):
            b = _UIT.button(parent, text, cmd, kind=kind, pal=self.PAL,
                            size=font_size, width=width)
            b.pack(side=tk.LEFT, padx=(0, 8), pady=1)
            return b

        def _check(parent, text, var, cmd):
            cb = tk.Checkbutton(parent, text=text, variable=var, command=cmd,
                                bg=CARD, fg="#c9d3e2",
                                activebackground=CARD, activeforeground=TEXT,
                                selectcolor=CARD2, relief=tk.FLAT, bd=0,
                                highlightthickness=0, cursor="hand2",
                                font=(_UIT.FONT, 9))
            cb.pack(side=tk.LEFT, padx=(0, 12))
            return cb

        root.title("鸡坤PVP助手")
        try:
            _ic = _logo_photo(64)
            if _ic is not None:
                root.iconphoto(True, _ic)
                self._icon_img = _ic
        except Exception:                  # noqa: BLE001
            pass
        _geo = str(_cfgt.get("window_geo") or "")
        _gw = _gh = 0
        try:
            _gs = _geo.split("+")[0]
            _gw, _gh = [int(x) for x in _gs.split("x")[:2]]
        except Exception:  # noqa: BLE001
            _gw = _gh = 0
        if _gw < 980 or _gh < 720 or (_gw >= 1000 and _gh < 800):
            _geo = ""
        if not _geo:
            _geo = "1100x860+80+40"
        try:
            root.geometry(_geo)
        except Exception:  # noqa: BLE001
            root.geometry("1100x860+80+40")
        root.minsize(980, 720)
        root.configure(bg=BG)
        # ---------- 顶栏 ----------
        header = tk.Frame(root, bg=BG)
        header.pack(fill=tk.X, padx=16, pady=(8, 4))
        _logo_img = _logo_photo(44, radius=11)
        if _logo_img is not None:
            self._logo_img = _logo_img
            tk.Label(header, image=_logo_img, bg=BG).pack(
                side=tk.LEFT, padx=(0, 12))
        else:
            _logo = tk.Canvas(header, width=42, height=42, bg=BG,
                              highlightthickness=0)
            _logo.pack(side=tk.LEFT, padx=(0, 12))

            def _round_rect(cv, x1, y1, x2, y2, r, fill):
                pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
                       x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
                       x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
                cv.create_polygon(pts, smooth=True, fill=fill, outline="")

            _round_rect(_logo, 1, 1, 41, 41, 11, ACCENT)
            _logo.create_text(21, 21, text="鸡", fill="#ffffff",
                              font=(_UIT.FONT, 17, "bold"))
        brand = tk.Frame(header, bg=BG)
        brand.pack(side=tk.LEFT)
        brow = tk.Frame(brand, bg=BG)
        brow.pack(anchor="w")
        tk.Label(brow, text="鸡坤PVP助手", bg=BG, fg=TEXT,
                 font=(_UIT.FONT, 16, "bold")).pack(side=tk.LEFT)
        tk.Label(brow, text="v%s" % getattr(_CP, "VERSION", "?"),
                 bg=CARD2, fg=self.PAL["accent"], padx=8, pady=1,
                 font=(_UIT.MONO, 9, "bold")).pack(side=tk.LEFT, padx=(10, 0))
        tk.Label(brand, text="TMF · 3v3 / 6v6 · 自动连打 · 策略 v3 · 自动回血",
                 bg=BG, fg=MUTED,
                 font=(_UIT.FONT, 9)).pack(anchor="w", pady=(2, 0))
        self.theme_btn = _UIT.button(header, "🌓 主题", self.toggle_theme,
                                     kind="ghost", pal=self.PAL, size=9,
                                     padx=12, pady=5)
        self.theme_btn.pack(side=tk.RIGHT, padx=(8, 0))
        self.status = tk.Label(header, text="● 空闲（未连接）", bg=CARD2,
                               fg=OK, padx=14, pady=5,
                               font=(_UIT.FONT, 10, "bold"))
        self.status.pack(side=tk.RIGHT)
        # ---------- 控制台 ----------
        ctl_outer = tk.Frame(root, bg=CARD, highlightthickness=1,
                             highlightbackground=BORDER)
        ctl_outer.pack(fill=tk.X, padx=16, pady=(0, 10))
        ctl = tk.Frame(ctl_outer, bg=CARD)
        ctl.pack(fill=tk.X, padx=14, pady=8)
        row1 = tk.Frame(ctl, bg=CARD)
        row1.pack(fill=tk.X)
        tk.Label(row1, text="账号", bg=CARD, fg=SUB, font=(_UIT.FONT, 9)).pack(
            side=tk.LEFT, padx=(0, 6))
        self.acc_var = tk.StringVar(
            value=("" if ACCOUNTS[0][1] == 0 else ACCOUNTS[0][0]))
        self.acc_box = ttk.Combobox(row1, textvariable=self.acc_var, width=26,
                                    values=[a[0] for a in ACCOUNTS],
                                    state="normal")
        self.acc_box.pack(side=tk.LEFT, padx=(0, 14))
        tk.Label(row1, text="模式", bg=CARD, fg=SUB, font=(_UIT.FONT, 9)).pack(
            side=tk.LEFT, padx=(0, 6))
        self.mode_var = tk.StringVar(value=MODES[0][0])
        self.mode_box = ttk.Combobox(row1, textvariable=self.mode_var, width=24,
                                     values=[m[0] for m in MODES],
                                     state="readonly")
        self.mode_box.pack(side=tk.LEFT, padx=(0, 16))
        self.login_btn = _btn(row1, "🔑 登录", self.login_account,
                              kind="primary", font_size=10)
        self.logout_btn = _btn(row1, "退出", self.logout_account,
                               kind="ghost", font_size=10)
        self.logout_btn.config(state=tk.DISABLED)
        self.login_info = tk.Label(row1, text="未登录", bg=CARD, fg="#FFCA7A",
                                   font=(_UIT.FONT, 9, "bold"))
        self.login_info.pack(side=tk.RIGHT)
        row2 = tk.Frame(ctl, bg=CARD)
        row2.pack(fill=tk.X, pady=(8, 0))
        self.start_btn = _btn(row2, "▶ 开始", self.start,
                              kind="primary", font_size=10)
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn = _btn(row2, "⏹ 停止", self.stop,
                             kind="danger", font_size=10)
        self.stop_btn.config(state=tk.DISABLED)
        self.force_btn = _btn(row2, "强制退出", self.force_stop,
                              kind="ghost", font_size=10)
        self.force_btn.config(state=tk.DISABLED)
        tk.Frame(row2, bg=BORDER, width=1, height=20).pack(
            side=tk.LEFT, padx=(2, 14))
        self.cont_var = tk.BooleanVar(value=True)
        try:
            self.cont_var.set(bool(self._load_cfg().get("continuous", True)))
        except Exception:  # noqa: BLE001
            pass
        _check(row2, "持续连打", self.cont_var, self._save_cont)
        self.pre_heal_var = tk.BooleanVar(value=True)
        self.bp_v2_var = tk.BooleanVar(value=True)
        self.matchup_var = tk.BooleanVar(value=True)
        try:
            _cfg0 = self._load_cfg()
            self.pre_heal_var.set(bool(_cfg0.get("pre_heal", True)))
            self.bp_v2_var.set(bool(_cfg0.get("bp_v2", True)))
            self.matchup_var.set(bool(_cfg0.get("matchup_switch", True)))
        except Exception:  # noqa: BLE001
            pass
        _check(row2, "赛前回血", self.pre_heal_var, self._save_pre_heal)
        _check(row2, "策略 v2", self.bp_v2_var, self._save_v2_opts)
        _check(row2, "主动换宠", self.matchup_var, self._save_v2_opts)
        inv_btn2 = _UIT.button(row2, "邀请好友", self.open_invite_dialog,
                               kind="ghost", pal=self.PAL, size=9,
                               padx=12, pady=5)
        inv_btn2.pack(side=tk.RIGHT)

        self.guide_tip = tk.Label(ctl, text="", bg=CARD, fg=MUTED,
                                  anchor="w", font=(_UIT.FONT, 8))
        self.guide_tip.pack(fill=tk.X, pady=(8, 0))

        # ---------- 我的推广码（高亮条） ----------
        invite_bar = tk.Frame(ctl, bg=CARD2, highlightthickness=1,
                              highlightbackground=self.PAL["border2"])
        invite_bar.pack(fill=tk.X, pady=(8, 0))
        tk.Frame(invite_bar, bg=GOLD, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(invite_bar, text="我的推广码", bg=CARD2, fg=self.PAL["accent"],
                 font=(_UIT.FONT, 9, "bold")).pack(side=tk.LEFT,
                                                   padx=(12, 8), pady=8)
        self.invite_badge_lbl = tk.Label(invite_bar, text=self._my_code_text(),
                                         bg=CARD2, fg=GOLD,
                                         font=(_UIT.MONO, 15, "bold"))
        self.invite_badge_lbl.pack(side=tk.LEFT, pady=8)
        self.invite_stats_lbl = tk.Label(
            invite_bar, text="推广：登录后显示",
            bg=CARD2, fg=SUB, font=(_UIT.FONT, 8))
        self.invite_stats_lbl.pack(side=tk.LEFT, padx=(12, 0))
        _cp_btn = _UIT.button(invite_bar, "复制推广码", self._copy_my_code,
                              kind="primary", pal=self.PAL, size=9,
                              padx=12, pady=5)
        _cp_btn.pack(side=tk.RIGHT, padx=(6, 10), pady=6)
        _iv_btn = _UIT.button(invite_bar, "邀请好友", self.open_invite_dialog,
                              kind="ghost", pal=self.PAL, size=9,
                              padx=12, pady=5)
        _iv_btn.pack(side=tk.RIGHT, pady=6)
        # ---------- 状态卡片 ----------
        stat_row = tk.Frame(root, bg=BG)
        stat_row.pack(fill=tk.X, padx=16, pady=(0, 10))
        for _c in range(4):
            stat_row.grid_columnconfigure(_c, weight=1, uniform="s")

        def _mkstat(col, title, color):
            _o, _v, _s = _UIT.stat_card(stat_row, self.PAL, title, color)
            _o.grid(row=0, column=col, sticky="nsew",
                    padx=(0 if col == 0 else 6, 0))
            _s.config(wraplength=250)
            return _v, _s

        self.stat_win, self.stat_cum = _mkstat(0, "今日战绩", OK)
        self.stat_hour, self.limit_status = _mkstat(1, "连打进度", ACCENT)
        self.stat_cur, self.stat_cur_sub = _mkstat(2, "本局 / 节奏", "#7C5CFF")
        self.peak_val, self.peak_status = _mkstat(3, "账号状态", WARN)
        # ---------- 标签页 ----------
        self._seg = _UIT.Segmented(root, self.PAL)
        self._seg.pack(fill=tk.BOTH, expand=True, padx=16, pady=(2, 0))
        self.notebook = self._seg
        tab_battle = tk.Frame(self._seg._cont, bg=BG)
        tab_data = tk.Frame(self._seg._cont, bg=BG)
        tab_tools = tk.Frame(self._seg._cont, bg=BG)
        self._seg.add(tab_battle, "战斗与日志")
        self._seg.add(tab_data, "数据与历史")
        self._seg.add(tab_tools, "工具与设置")

        # 底栏并入顶栏右侧（省高度）：小红书入口默认隐藏，有推广时显示
        self._xhs_name = ""
        self._xhs_url = ""
        self.xhs_label = tk.Label(header, text="", bg=BG, fg=GOLD,
                                  font=(_UIT.FONT, 8, "bold"))
        self.xhs_copy_btn = _UIT.button(header, "复制账号", self._copy_xhs,
                                        kind="sub", pal=self.PAL, size=8,
                                        padx=8, pady=2)
        self.xhs_open_btn = _UIT.button(header, "打开主页", self._open_xhs,
                                        kind="sub", pal=self.PAL, size=8,
                                        padx=8, pady=2)
        # ---------- 战斗 tab（左战斗 / 右日志） ----------
        _main = tk.Frame(tab_battle, bg=BG)
        _main.pack(fill=tk.BOTH, expand=True)
        _main.grid_columnconfigure(0, weight=3, uniform="m")
        _main.grid_columnconfigure(1, weight=2, uniform="m")
        _main.grid_rowconfigure(0, weight=1)
        _bcard = tk.Frame(_main, bg=CARD, highlightthickness=1,
                          highlightbackground=BORDER)
        _bcard.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        battle_body = tk.Frame(_bcard, bg=CARD)
        battle_body.pack(fill=tk.BOTH, expand=True, padx=14, pady=(8, 8))
        _btitle = tk.Frame(battle_body, bg=CARD)
        _btitle.pack(fill=tk.X)
        tk.Frame(_btitle, bg=ACCENT, width=3, height=14).pack(side=tk.LEFT,
                                                             padx=(0, 8))
        tk.Label(_btitle, text="实时战斗", bg=CARD, fg=TEXT, anchor="w",
                 font=(_UIT.FONT, 10, "bold")).pack(side=tk.LEFT)
        stage = tk.Frame(battle_body, bg=CARD)
        stage.pack(fill=tk.X, pady=(8, 0))
        stage.grid_columnconfigure(0, weight=1)
        stage.grid_columnconfigure(2, weight=1)
        mine = tk.Frame(stage, bg=CARD)
        mine.grid(row=0, column=0, sticky="w")
        _av1 = tk.Frame(mine, bg=CARD2, highlightthickness=1,
                        highlightbackground=BORDER)
        _av1.pack(side=tk.LEFT)
        self.my_av = tk.Label(_av1, bg=CARD2, fg=MUTED, text="?",
                              width=4, height=2)
        self.my_av.pack(padx=5, pady=5)
        my_txt = tk.Frame(mine, bg=CARD)
        my_txt.pack(side=tk.LEFT, padx=(10, 0), anchor="w")
        self.my_name = tk.Label(my_txt, text="我方：--",
                                fg=("#8FD0FF" if self.PAL["name"] == "dark"
                                    else self.PAL["accent"]), bg=CARD,
                                anchor="w", font=(_UIT.FONT, 12, "bold"))
        self.my_name.pack(anchor="w")
        self.my_hp = tk.Label(my_txt, text="HP --", fg=SUB, bg=CARD,
                              anchor="w", font=(_UIT.MONO, 9))
        self.my_hp.pack(anchor="w", pady=(2, 0))
        self.my_hpbar = tk.Canvas(my_txt, width=200, height=10,
                                  bg=self.PAL["hpbarbg"],
                                  highlightthickness=0)
        self.my_hpbar.pack(anchor="w", pady=(3, 0))
        vs = tk.Label(stage, text="VS", bg=CARD, fg="#3A4560",
                      font=(_UIT.FONT, 13, "bold"))
        vs.grid(row=0, column=1, padx=12)
        foe = tk.Frame(stage, bg=CARD)
        foe.grid(row=0, column=2, sticky="e")
        _av2 = tk.Frame(foe, bg=CARD2, highlightthickness=1,
                        highlightbackground=BORDER)
        _av2.pack(side=tk.RIGHT)
        self.opp_av = tk.Label(_av2, bg=CARD2, fg=MUTED, text="?",
                               width=4, height=2)
        self.opp_av.pack(padx=5, pady=5)
        opp_txt = tk.Frame(foe, bg=CARD)
        opp_txt.pack(side=tk.RIGHT, padx=(0, 10), anchor="e")
        self.opp_name = tk.Label(opp_txt, text="对手：--",
                                 fg=("#FFB3A7" if self.PAL["name"] == "dark"
                                     else self.PAL["danger"]),
                                 bg=CARD, anchor="e",
                                 font=(_UIT.FONT, 12, "bold"))
        self.opp_name.pack(anchor="e")
        self.opp_hp = tk.Label(opp_txt, text="HP --", fg=SUB, bg=CARD,
                               anchor="e", font=(_UIT.MONO, 9))
        self.opp_hp.pack(anchor="e", pady=(2, 0))
        self.opp_hpbar = tk.Canvas(opp_txt, width=200, height=10,
                                   bg=self.PAL["hpbarbg"],
                                   highlightthickness=0)
        self.opp_hpbar.pack(anchor="e", pady=(3, 0))
        lrow = tk.Frame(battle_body, bg=CARD)
        lrow.pack(fill=tk.X, pady=(8, 0))
        tk.Label(lrow, text="我方阵容", bg=CARD, fg=self.PAL["accent"],
                 font=(_UIT.FONT, 8, "bold")).pack(side=tk.LEFT)
        self.lineup_my_av = tk.Frame(lrow, bg=CARD)
        self.lineup_my_av.pack(side=tk.LEFT, padx=(8, 8))
        self.lineup_my_txt = tk.Label(lrow, text="", fg=SUB, bg=CARD,
                                      font=(_UIT.FONT, 8),
                                      anchor="w", justify="left")
        self.lineup_my_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)
        lrow2 = tk.Frame(battle_body, bg=CARD)
        lrow2.pack(fill=tk.X, pady=(3, 0))
        tk.Label(lrow2, text="对手阵容", bg=CARD, fg=self.PAL["danger"],
                 font=(_UIT.FONT, 8, "bold")).pack(side=tk.LEFT)
        self.lineup_opp_av = tk.Frame(lrow2, bg=CARD)
        self.lineup_opp_av.pack(side=tk.LEFT, padx=(8, 8))
        self.lineup_opp_txt = tk.Label(lrow2, text="", fg=SUB, bg=CARD,
                                       font=(_UIT.FONT, 8),
                                       anchor="w", justify="left")
        self.lineup_opp_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.battle_label = tk.Label(battle_body, text="本局战斗：等待开始…",
                                     fg=self.PAL["sub"], bg=CARD, anchor="w",
                                     justify="left", font=(_UIT.FONT, 9))
        self.battle_label.pack(fill=tk.X, pady=(4, 2))
        self.battle = ttk.Treeview(battle_body, style="Dark.Treeview",
                                   columns=("round", "my", "myhp", "skill",
                                            "opp", "opphp"),
                                   show="headings", height=2)
        for key, title, width in (("round", "回合", 48), ("my", "我方", 86),
                                  ("myhp", "我方HP", 72), ("skill", "技能", 104),
                                  ("opp", "对手", 86), ("opphp", "对手HP", 72)):
            self.battle.heading(key, text=title)
            self.battle.column(key, width=width, anchor="center")
        self.battle.pack(fill=tk.BOTH, expand=True, pady=(0, 0))

        # 右：运行日志
        _lcard = tk.Frame(_main, bg=CARD, highlightthickness=1,
                          highlightbackground=BORDER)
        _lcard.grid(row=0, column=1, sticky="nsew")
        log_body = tk.Frame(_lcard, bg=CARD)
        log_body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(10, 10))
        _lgbar = tk.Frame(log_body, bg=CARD)
        _lgbar.pack(fill=tk.X)
        tk.Frame(_lgbar, bg=ACCENT, width=3, height=14).pack(side=tk.LEFT,
                                                            padx=(0, 8))
        tk.Label(_lgbar, text="运行日志", bg=CARD, fg=TEXT, anchor="w",
                 font=(_UIT.FONT, 10, "bold")).pack(side=tk.LEFT)
        self.log_count = tk.Label(_lgbar, text="0 行", bg=CARD, fg=SUB,
                                  font=(_UIT.FONT, 8))
        self.log_count.pack(side=tk.LEFT, padx=(8, 0))
        self.log_auto = tk.BooleanVar(value=True)
        tk.Checkbutton(_lgbar, text="自动滚动", variable=self.log_auto,
                       bg=CARD, fg="#c9d3e2", activebackground=CARD,
                       activeforeground=TEXT, selectcolor=CARD2,
                       relief=tk.FLAT, bd=0, highlightthickness=0,
                       cursor="hand2",
                       font=(_UIT.FONT, 8)).pack(side=tk.RIGHT, padx=(8, 0))
        _cb = _UIT.button(_lgbar, "复制", self._copy_log, kind="sub",
                          pal=self.PAL, size=8, padx=8, pady=2)
        _cb.pack(side=tk.RIGHT, padx=(6, 0))
        _cc = _UIT.button(_lgbar, "清空", self._clear_log, kind="sub",
                          pal=self.PAL, size=8, padx=8, pady=2)
        _cc.pack(side=tk.RIGHT)
        self.log = scrolledtext.ScrolledText(
            log_body, bg=self.PAL["logbg"], fg=self.PAL["logfg"],
            insertbackground=TEXT, bd=0, highlightthickness=1,
            highlightbackground=BORDER, padx=8, pady=6,
            font=(_UIT.MONO, 9), height=5)
        self.log.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        for _tag, _col in (("ok", OK), ("warn", WARN), ("err", DANGER),
                           ("info", ACCENT),
                           ("heal", ("#FF9FD6" if self.PAL["name"] == "dark"
                                     else "#C25AA8")),
                           ("stat", OK)):
            self.log.tag_configure(_tag, foreground=_col)
        # ---------- 数据 tab ----------
        data_row = tk.Frame(tab_data, bg=BG)
        data_row.pack(fill=tk.X)
        data_row.grid_columnconfigure(0, weight=3, uniform="m")
        data_row.grid_columnconfigure(1, weight=2, uniform="m")
        left_col = tk.Frame(data_row, bg=BG)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        right_col = tk.Frame(data_row, bg=BG)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        trend_body, _t = _card(left_col, "近 7 天胜率", pady=(6, 0))
        self.trend_canvas = tk.Canvas(trend_body, height=96,
                                       bg=self.PAL["card2"],
                                      highlightthickness=0)
        self.trend_canvas.pack(fill=tk.BOTH, expand=True)
        speed_body, _s = _card(right_col, "匹配速度（本账号今日）", pady=(6, 0))
        self.speed_label = tk.Label(speed_body, text="今日匹配：--", fg="#9cc7ff",
                                    bg=CARD, anchor="w",
                                    font=("Microsoft YaHei", 8))
        self.speed_label.pack(fill=tk.X)
        self.speed = ttk.Treeview(speed_body, style="Dark.Treeview",
                                  columns=("mode", "n", "avg", "med",
                                           "fast", "fastest", "slowest"),
                                  show="headings", height=2)
        for key, title, width in (("mode", "模式", 80), ("n", "局数", 44),
                                  ("avg", "平均", 60), ("med", "中位", 60),
                                  ("fast", "<2s", 50), ("fastest", "最快", 54),
                                  ("slowest", "最慢", 54)):
            self.speed.heading(key, text=title)
            self.speed.column(key, width=width, anchor="center")
        self.speed.pack(fill=tk.X, pady=(2, 0))
        self.speed_hour = tk.Label(speed_body, text="", fg=SUB, bg=CARD, anchor="w",
                                   font=("Microsoft YaHei", 8))
        self.speed_hour.pack(fill=tk.X)
        hist_body, _h = _card(tab_data, "历史对局（双击查看详情）", pady=(6, 0))
        self.history = ttk.Treeview(hist_body, style="Dark.Treeview",
                                    columns=("ts", "session", "game", "rounds",
                                             "queue", "result", "reason"),
                                    show="headings", height=6)
        for key, title in zip(self.history["columns"],
                              ("对局时间", "会话", "局次", "回合", "匹配秒数", "结果", "结束原因")):
            self.history.heading(key, text=title)
            self.history.column(key, width=160 if key == "ts" else 100,
                                anchor="w" if key in ("ts", "reason") else "center")
        self.history.pack(fill=tk.X)
        self.history.bind("<Double-1>", self._show_history_detail)

        # ---------- 工具 tab ----------
        tools_body, _tl = _card(tab_tools, "工具与设置", pady=(8, 6))
        trow1 = tk.Frame(tools_body, bg=CARD)
        trow1.pack(fill=tk.X)
        tk.Label(trow1, text="数据", bg=CARD, fg=SUB, width=6, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        _btn(trow1, "今日战报", self.make_daily_report, kind="ok", width=9)
        _btn(trow1, "导出CSV", self.export_today_csv, kind="ghost", width=8)
        _btn(trow1, "打开日志目录", self.open_log_dir, kind="ghost", width=11)
        _btn(trow1, "清空显示", lambda: self.log.delete("1.0", tk.END),
             kind="ghost", width=8)
        _btn(trow1, "设置", self.open_settings, kind="primary", width=8)
        _btn(trow1, "打包日志", self._pack_logs, kind="ghost", width=9)
        _btn(trow1, "战报复盘", self.open_battle_review, kind="ghost", width=9)
        if getattr(_CP, "FROZEN", False) or os.environ.get("FLASH_UPDATE_FORCE") == "1":
            _btn(trow1, "检查更新", self.check_updates, kind="ghost", width=9)
        trow_sp = tk.Frame(tools_body, bg=CARD)
        trow_sp.pack(fill=tk.X, pady=(10, 0))
        tk.Label(trow_sp, text="脚本方案", bg=CARD, fg=SUB, width=6, anchor="w",
                 font=(_UIT.FONT, 9)).pack(side=tk.LEFT)
        try:
            _sp_cur = str(self._load_cfg().get("script_package") or "")
        except Exception:  # noqa: BLE001
            _sp_cur = ""
        _sp_names = self._script_package_names()
        self.script_pkg_var = tk.StringVar(
            value=_sp_cur if _sp_cur in _sp_names else "关闭（默认）")
        self.script_pkg_box = ttk.Combobox(trow_sp,
                                           textvariable=self.script_pkg_var,
                                           values=_sp_names, width=26,
                                           state="readonly")
        self.script_pkg_box.pack(side=tk.LEFT)
        self.script_pkg_box.bind("<<ComboboxSelected>>",
                                 self._on_script_pkg_change)
        tk.Label(trow_sp, text="（默认关闭；切换后下次「开始」生效）",
                 bg=CARD, fg=MUTED,
                 font=(_UIT.FONT, 8)).pack(side=tk.LEFT, padx=(8, 0))
        trow2 = tk.Frame(tools_body, bg=CARD)
        trow2.pack(fill=tk.X, pady=(8, 0))
        tk.Label(trow2, text="阵容", bg=CARD, fg=SUB, width=6, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        self.lineup_btn = _btn(trow2, "阵容:自动", self.toggle_lineup,
                               kind="ghost", width=10)
        _btn(trow2, "阵容编辑", self.open_lineup_editor, kind="ghost", width=9)
        _btn(trow2, "保存阵容A", lambda: self.save_lineup("A"), kind="ghost", width=9)
        _btn(trow2, "保存阵容B", lambda: self.save_lineup("B"), kind="ghost", width=9)
        trow3 = tk.Frame(tools_body, bg=CARD)
        trow3.pack(fill=tk.X, pady=(10, 0))
        tk.Label(trow3, text="说明", bg=CARD, fg=SUB, width=6, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        tk.Label(trow3, text="排队中点停止会取消匹配；对局中会等本局打完再退出。"
                             "  阵容预设保存后 BP 严格按预设选人。",
                 bg=CARD, fg=SUB, justify="left",
                 font=("Microsoft YaHei", 8)).pack(side=tk.LEFT)
        trow4 = tk.Frame(tools_body, bg=CARD)
        trow4.pack(fill=tk.X, pady=(10, 0))
        tk.Label(trow4, text="反馈", bg=CARD, fg=SUB, width=6, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        _btn(trow4, "📨 反馈问题", self.open_feedback, kind="ok", width=11)
        _btn(trow4, "新手引导", self.open_onboarding, kind="ghost", width=8)
        _btn(trow4, "解除冷却", self._clear_risk_cooldown, kind="ghost", width=8)
        tk.Label(trow4, text="卡住/掉线/匹配失败等可直接提交，自动带版本和账号，"
                             "后台会收到提醒。",
                 bg=CARD, fg=SUB, justify="left",
                 font=("Microsoft YaHei", 8)).pack(side=tk.LEFT, padx=(6, 0))

        for selector in (self.acc_box, self.mode_box):
            selector.bind("<<ComboboxSelected>>",
                          lambda event: self.refresh_cumulative())

        try:
            _cfgr = self._load_cfg()
            if (not _cfgr.get("risk_accepted")
                    and os.environ.get("FLASH_GUI_NO_CONSENT") != "1"):
                _ok = messagebox.askyesno(
                    "使用须知 / 风险提示",
                    "本工具是第三方协议客户端，非官方软件。\n\n"
                    "· 使用本工具可能违反游戏用户协议，存在账号被限制/封禁的风险；\n"
                    "· 本工具完全免费，不收集账号密码；登录凭据只保存在本机并用 DPAPI 加密；\n"
                    "· 请在了解并自愿承担风险的前提下使用。\n\n"
                    "是否同意并继续？")
                if not _ok:
                    self.root.destroy()
                    return
                _cfgr["risk_accepted"] = True
                self._save_cfg(_cfgr)
        except Exception:  # noqa: BLE001
            pass
        self._cur = {}
        self.refresh_cumulative()
        try:
            self._refresh_lineup_btn()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.refresh_peak_status()
        except Exception:  # noqa: BLE001
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._preflight = None
        self._env_seq = 0
        self._switch_until = {}
        self._session_epoch = 0
        self._enter_fail_until = 0.0       # v1.9.11 45137/冷却后的进程内防连点
        self.root.after(250, self._check_env_async)
        self.root.after(1000, self._cooldown_tick)
        self._update_session_ui()
        try:
            if (_OB is not None and os.environ.get("FLASH_GUI_NO_GUIDE") != "1"
                    and _OB.should_show(self._load_cfg())):
                self.root.after(900, self.open_onboarding)
        except Exception:  # noqa: BLE001
            pass
        try:
            if (getattr(_CP, "FROZEN", False)
                    or os.environ.get("FLASH_UPDATE_FORCE") == "1") \
                    and os.environ.get("FLASH_UPDATE_NOCHECK") != "1":
                self.root.after(2500, self._auto_update_check)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.after(2200, self._load_promo)
        except Exception:              # noqa: BLE001
            pass
        try:
            self.root.after(1600, self._init_invite)
        except Exception:              # noqa: BLE001
            pass
        if os.environ.get("FLASH_GUI_AUTOTEST") in ("login", "start"):
            self.root.after(1200, self._autotest_flow)
        if os.environ.get("FLASH_GUI_DEMO") == "1":
            self.root.after(1200, self._demo_battle)
        elif os.environ.get("FLASH_GUI_DEMO") == "2":
            self.root.after(1500, self.open_lineup_editor)
        elif os.environ.get("FLASH_GUI_DEMO") == "3":
            self.root.after(800, lambda: self.notebook.select(1))
        elif os.environ.get("FLASH_GUI_DEMO") == "4":
            self.root.after(800, lambda: self.notebook.select(2))
        try:
            import threading as _th
            import feedback_client as _FBQ

            def _flush_fb():
                try:
                    _FBQ.flush_queue()
                except Exception:          # noqa: BLE001
                    pass

            _th.Thread(target=_flush_fb, daemon=True).start()
        except Exception:                  # noqa: BLE001
            pass

    # ---------- 统计 ----------
    STATS_FILE = os.path.join(WORK, "match_stats.jsonl")

    def refresh_cumulative(self):
        recs = []
        try:
            with open(self.STATS_FILE, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            recs.append(json.loads(line))
                        except Exception:
                            pass
        except OSError:
            pass
        self._all_recs = [r for r in recs if isinstance(r, dict)]
        self.refresh_speed()
        try:
            self.refresh_trend()
        except Exception:  # noqa: BLE001
            pass
        uid = str(self.parse_uid())
        mode = str(self.parse_mode()[0])
        recs = [r for r in recs if isinstance(r, dict) and
                str(r.get("uid")) == uid and str(r.get("mode")) == mode]
        for item in self.history.get_children():
            self.history.delete(item)
        self._hist_recs = list(reversed(recs))
        for record in reversed(recs):
            won = record.get("won")
            result = "胜" if won is True else "负" if won is False else "未知"
            reason = {"settlement": "结算", "timeout": "超时", "disconnect": "断线"}.get(record.get("end_reason"), "未知")
            self.history.insert("", "end", values=(
                record.get("ts") or "—", str(record.get("session_id") or "—")[:12],
                record.get("round_index", "—"), record.get("rounds"), record.get("match_s"), result, reason))
        if not recs:
            self.stat_win.config(text="--")
            self.stat_cum.config(text="暂无对局记录")
            try:
                self.stat_cur_sub.config(text="")
            except Exception:  # noqa: BLE001
                pass
            return
        n = len(recs)
        enters = [r["enter_s"] for r in recs if isinstance(r.get("enter_s"), (int, float))]
        matchs = [r["match_s"] for r in recs if isinstance(r.get("match_s"), (int, float))]
        rounds = [r["rounds"] for r in recs if isinstance(r.get("rounds"), (int, float))]
        wins = sum(1 for r in recs if r.get("won") is True)
        losses = sum(1 for r in recs if r.get("won") is False)
        def avg(values):
            return sum(values) / len(values)
        _wr = int(round(100.0 * wins / n)) if n else 0
        self.stat_win.config(text="%d%%" % _wr)
        self.stat_cum.config(text="%d 胜 · %d 负 · 共 %d 局" % (wins, losses, n))
        try:
            self.stat_cur_sub.config(text=(
                "均进巅峰 %s · 均匹配 %s · 均回合 %s"
                % (("%.2fs" % avg(enters)) if enters else "--",
                   ("%.2fs" % avg(matchs)) if matchs else "--",
                   ("%.1f" % avg(rounds)) if rounds else "--")))
        except Exception:  # noqa: BLE001
            pass

    def refresh_speed(self):
        """匹配速度统计：本账号今日，按模式 + 分小时。"""
        import statistics
        recs = getattr(self, "_all_recs", []) or []
        uid = str(self.parse_uid())
        today = time.strftime("%Y-%m-%d")
        rows = [r for r in recs
                if str(r.get("uid")) == uid and str(r.get("ts", "")).startswith(today)
                and isinstance(r.get("match_s"), (int, float))]

        def _stats(sub):
            vals = [r["match_s"] for r in sub]
            if not vals:
                return None
            vals.sort()
            n = len(vals)
            fast = sum(1 for v in vals if v < 2.0) / n
            return {"n": n, "avg": sum(vals) / n, "med": statistics.median(vals),
                    "fast": fast, "min": vals[0], "max": vals[-1]}

        allst = _stats(rows)
        if not allst:
            self.speed_label.config(text="匹配速度（本账号今日）：暂无记录")
            for item in self.speed.get_children():
                self.speed.delete(item)
            self.speed_hour.config(text="")
            return
        self.speed_label.config(text=(
            "匹配速度（本账号今日）：共 %d 局 | 平均 %.2fs | 中位 %.2fs | <2秒 %.0f%%"
            % (allst["n"], allst["avg"], allst["med"], allst["fast"] * 100)))
        for item in self.speed.get_children():
            self.speed.delete(item)

        def _add(name, sub):
            st = _stats(sub)
            if not st:
                return
            self.speed.insert("", "end", values=(
                name, st["n"], "%.2fs" % st["avg"], "%.2fs" % st["med"],
                "%.0f%%" % (st["fast"] * 100),
                "%.2fs" % st["min"], "%.2fs" % st["max"]))

        _add("全部", rows)
        _add("3v3", [r for r in rows if r.get("mode") == 1])
        _add("6v6", [r for r in rows if r.get("mode") == 2])
        # 分小时
        by_hour = {}
        for r in rows:
            hh = str(r.get("ts", ""))[11:13]
            if hh:
                by_hour.setdefault(hh, []).append(r)
        parts = []
        for hh in sorted(by_hour):
            st = _stats(by_hour[hh])
            if st:
                parts.append("%s点 %.2fs/%d局" % (hh, st["avg"], st["n"]))
        self.speed_hour.config(text="分时：" + (" | ".join(parts) if parts else "--"))

    PEAK_WATCH_LOG = os.path.join(WORK, "peak_watch_log.txt")
    PEAK_AUTO_LOG = os.path.join(WORK, "auto_validate_log.txt")

    def refresh_limits(self):
        """每日局数上限 + 巅峰时段判断（时段为经验推测，以最近探测结果为准）。"""
        try:
            cfg = dict(_DEFAULT_SETTINGS)
            if os.path.exists(SETTINGS):
                with open(SETTINGS, encoding="utf-8") as fh:
                    cfg.update(json.load(fh))
        except Exception:
            cfg = dict(_DEFAULT_SETTINGS)
        daily_max = int(cfg.get("daily_max_matches", 30) or 30)
        uid = str(self.parse_uid())
        today = time.strftime("%Y-%m-%d")
        n = 0
        try:
            with open(self.STATS_FILE, encoding="utf-8") as fh:
                for ln in fh:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        r = json.loads(ln)
                    except Exception:
                        continue
                    if str(r.get("uid")) == uid and str(r.get("ts", "")).startswith(today):
                        n += 1
        except OSError:
            pass
        remaining = max(0, daily_max - n)
        lt = time.localtime()
        weekend = lt.tm_wday >= 5
        hour = lt.tm_hour + lt.tm_min / 60.0
        open_from = 10.0 if weekend else 18.0
        if hour < open_from:
            remain_h = open_from - hour
            window = "未到开放时间（约 %.1f 小时后）" % remain_h
            hint = "推测"
        elif hour >= 23.5:
            window = "已过开放时间"
            hint = "推测"
        else:
            window = "开放时段内"
            hint = "推测"
        extra = ""
        if remaining <= 0:
            extra = "（今日已达上限，明日 00:00 重置）"
        self.stat_hour.config(text="%d / %d" % (n, daily_max))
        _sub = "今日已打 · %s" % window
        if extra:
            _sub += " · 已上限"
        self.limit_status.config(text=_sub,
                                 fg=(self.PAL["ok"] if remaining > 0
                                     else self.PAL["danger"]))

    def refresh_peak_status(self):
        """读取探测日志，显示：最近探测时间、各账号能否进巅峰、检测器是否在跑。"""
        import re as _re

        def _read(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    return [ln.strip() for ln in fh if ln.strip()][-100:]
            except OSError:
                return []

        lines = _read(self.PEAK_WATCH_LOG) + _read(self.PEAK_AUTO_LOG)
        if not lines:
            self.peak_val.config(text="--")
            self.peak_status.config(text="暂无探测记录", fg=self.PAL["muted"])
            self.root.after(20000, self.refresh_peak_status)
            return
        pat = _re.compile(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] probe (\d+): (可进巅峰|仍不可进)")
        latest, last_ts, last_ok_ts = {}, "", ""
        for ln in lines:
            m = pat.search(ln)
            if not m:
                continue
            ts, uid, res = m.group(1), m.group(2), m.group(3)
            latest[uid] = (ts, res)
            if ts > last_ts:
                last_ts = ts
            if res == "可进巅峰" and ts > last_ok_ts:
                last_ok_ts = ts
        running = False
        try:
            for path in (self.PEAK_WATCH_LOG, self.PEAK_AUTO_LOG):
                if os.path.exists(path) and (time.time() - os.path.getmtime(path)) < 40 * 60:
                    running = True
        except OSError:
            pass
        parts = []
        for uid in ("916411792", "918384667"):
            item = latest.get(uid)
            if item:
                ok = item[1] == "可进巅峰"
                parts.append("%s:%s %s" % (uid[-3:], item[0][11:16],
                                           "✅可进" if ok else "❌不可进"))
        if last_ok_ts:
            head = "✅ 最近可进巅峰 %s" % last_ok_ts[11:16]
            fg = "#6c6"
        elif last_ts:
            head = "最近探测 %s（未开放/受限）" % last_ts[11:16]
            fg = "#c96"
        else:
            head = "暂无有效探测"
            fg = "#888"
        self.peak_val.config(text=("可进" if last_ok_ts else
                                   ("受限" if last_ts else "--")), fg=fg)
        _ts_txt = (last_ok_ts or last_ts or "")[11:16] or "--"
        self.peak_status.config(
            text="最近 %s · 检测器%s" % (_ts_txt,
                                         "运行中" if running else "未运行"),
            fg=self.PAL["sub"])
        try:
            self.refresh_limits()
        except Exception:
            pass
        self.root.after(20000, self.refresh_peak_status)

    def _open_log_dir(self):
        try:
            d = os.path.join(WORK, "logs")
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("日志目录", "打开失败：%r" % (str(e)[:100],))

    def open_battle_review(self):
        """战报复盘：解析本地日志，生成并打开复盘报告。"""
        try:
            self.status.config(text="正在复盘…", fg="#8cf")
            r = subprocess.run(_CP.child_cmd("review"),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", cwd=WORK, timeout=120)
            d = os.path.join(WORK, "战报")
            cands = []
            if os.path.isdir(d):
                cands = [os.path.join(d, fn) for fn in os.listdir(d)
                         if fn.startswith("复盘_") and fn.endswith(".md")]
            if cands:
                path = max(cands, key=os.path.getmtime)
                self.status.config(text="复盘已生成：%s" % os.path.basename(path),
                                   fg="#8f8")
                try:
                    os.startfile(path)
                except OSError:
                    pass
            else:
                tail = ((r.stdout or "") + (r.stderr or ""))[-160:]
                self.status.config(text="复盘失败：%s" % tail, fg="#f88")
        except Exception as e:  # noqa: BLE001
            self.status.config(text="复盘异常: %r" % (str(e)[:80],), fg="#f88")

    def _pack_logs(self):
        """把日志打包成 zip，方便反馈排查。"""
        import zipfile
        try:
            logd = os.path.join(WORK, "logs")
            os.makedirs(logd, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            out = os.path.join(logd, "反馈_%s.zip" % stamp)
            info = [
                "time=%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                "version=%s" % getattr(_CP, "VERSION", "?"),
                "frozen=%s" % getattr(_CP, "FROZEN", False),
                "work=%s" % WORK,
                "python=%s" % sys.version.split()[0],
                "platform=%s" % sys.platform,
            ]
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("system_info.txt", "\n".join(info))
                for fn in os.listdir(logd):
                    if fn.lower().endswith((".log", ".txt", ".json", ".jsonl")):
                        zf.write(os.path.join(logd, fn), fn)
                # 统计/设置也带上
                for extra in ("match_stats.jsonl", "client_settings.json"):
                    fp = os.path.join(WORK, extra)
                    self._dbg("[invite] base=%s exists=%s" % (base, os.path.isfile(fp)))
                    if os.path.isfile(fp):
                        zf.write(fp, extra)
            try:
                os.startfile(out)
            except OSError:
                pass
            messagebox.showinfo("打包日志", "已生成：\n%s" % out)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("打包日志", "失败：%r" % (str(e)[:120],))

    def _cur_uid(self):
        try:
            import re as _re
            m = _re.search(r"(\d{5,})", str(self.acc_var.get() or ""))
            return int(m.group(1)) if m else 0
        except Exception:                  # noqa: BLE001
            return 0

    def _cur_mode_short(self):
        try:
            txt = str(self.mode_var.get() or "")
            if "6v6" in txt or "66" in txt:
                return "6v6"
            if "3v3" in txt or "33" in txt:
                return "3v3"
            return txt[:10]
        except Exception:                  # noqa: BLE001
            return ""

    def open_feedback(self):
        top = tk.Toplevel(self.root)
        top.title("问题反馈")
        top.configure(bg="#0b0e14")
        top.geometry("+%d+%d" % (self.root.winfo_rootx() + 80,
                                 self.root.winfo_rooty() + 60))
        top.grab_set()
        body = tk.Frame(top, bg="#0b0e14", padx=16, pady=14)
        body.pack(fill=tk.BOTH, expand=True)
        tk.Label(body, text="遇到什么问题？", bg="#0b0e14", fg="#c3cad8",
                 font=("Microsoft YaHei", 10, "bold")).pack(anchor="w")
        cat_var = tk.StringVar(value="卡住/不动")
        ttk.Combobox(body, textvariable=cat_var, state="readonly",
                     values=list(_FB_CATS), width=24).pack(anchor="w", pady=(6, 8))
        txt = tk.Text(body, height=6, width=46, bg="#1b2230", fg="#e7ebf3",
                      insertbackground="#e7ebf3", relief=tk.FLAT,
                      font=("Microsoft YaHei", 9))
        txt.pack(fill=tk.X)
        tk.Label(body, text="（可选）联系方式 QQ/微信，方便回复你",
                 bg="#0b0e14", fg="#8b93a7", font=("Microsoft YaHei", 8)).pack(anchor="w", pady=(8, 0))
        contact_var = tk.StringVar()
        tk.Entry(body, textvariable=contact_var, width=30, bg="#1b2230",
                 fg="#e7ebf3", insertbackground="#e7ebf3",
                 relief=tk.FLAT).pack(anchor="w", pady=(2, 10))
        tk.Label(body, text="自动附带版本/账号/机器信息，不含账号密码；有日志会一并分析。",
                 bg="#0b0e14", fg="#8b93a7", font=("Microsoft YaHei", 8)).pack(anchor="w")
        btns = tk.Frame(body, bg="#0b0e14")
        btns.pack(fill=tk.X, pady=(10, 0))
        stat_lbl = tk.Label(btns, text="", bg="#0b0e14", fg="#8b93a7",
                            font=("Microsoft YaHei", 8))
        stat_lbl.pack(side=tk.LEFT)

        def _do_submit():
            content = txt.get("1.0", tk.END).strip()
            if not content:
                stat_lbl.config(text="请先描述问题", fg="#f88")
                return
            sub_btn.config(state=tk.DISABLED)
            stat_lbl.config(text="正在提交…", fg="#8b93a7")

            def _worker():
                try:
                    import feedback_client as _FB
                    ok, msg = _FB.submit(self._cur_uid(), cat_var.get(),
                                         content, contact_var.get(),
                                         self._cur_mode_short())
                except Exception as e:          # noqa: BLE001
                    ok, msg = False, "提交失败：%s" % (str(e)[:80],)

                def _done():
                    stat_lbl.config(text=msg, fg="#38d39f" if ok else "#ffb454")
                    sub_btn.config(state=tk.NORMAL)
                    if ok:
                        self._log("[反馈] 已提交：%s" % cat_var.get(), "ok")
                        top.after(900, top.destroy)
                try:
                    self.root.after(0, _done)
                except Exception:              # noqa: BLE001
                    pass

            import threading as _th
            _th.Thread(target=_worker, daemon=True).start()

        def _mkbtn(parent, text, cmd, primary=False):
            b = tk.Button(parent, text=text, command=cmd,
                          bg=("#4f8cff" if primary else "#1b2230"),
                          fg=("#ffffff" if primary else "#cfd6e3"),
                          activebackground=("#3d74d8" if primary else "#26303f"),
                          activeforeground="#ffffff", relief=tk.FLAT, bd=0,
                          padx=12, pady=3, cursor="hand2",
                          font=("Microsoft YaHei", 9))
            return b

        sub_btn = _mkbtn(btns, "提交反馈", _do_submit, primary=True)
        sub_btn.pack(side=tk.RIGHT)
        _mkbtn(btns, "取消", top.destroy).pack(side=tk.RIGHT, padx=(0, 8))

        try:
            self._theme_dialog(top)
        except Exception:  # noqa: BLE001
            pass
    SETTING_FIELDS = (
        ("daily_max_matches", "每日最多对局数", 150),
        ("max_per_hour", "每小时最多进巅峰次数", 12),
        ("min_gap", "两次进巅峰最短间隔（秒）", 60),
        ("rounds", "非连打模式局数", 2),
        ("match_total_sec", "单局最长等待（秒）", 180),
        ("inter_game_delay", "局间额外安全间隔（秒）", 8),
        ("human_pace_min", "局间节奏下限（秒）", 5),
        ("human_pace_max", "局间节奏上限（秒）", 20),
        ("ai_switch_value", "AI换人阈值（0=关闭）", 18),
    )

    def toggle_theme(self):
        """切换暗色/浅色主题（保存后自动重启界面）。"""
        try:
            cfg = self._load_cfg()
        except Exception:                  # noqa: BLE001
            cfg = {}
        nxt = "light" if str(cfg.get("theme") or "dark") == "dark" else "dark"
        cfg["theme"] = nxt
        try:
            cfg["window_geo"] = self.root.geometry()
        except Exception:                  # noqa: BLE001
            pass
        self._save_cfg(cfg)
        try:
            self._restart_client()
        except Exception as e:             # noqa: BLE001
            messagebox.showinfo("主题", "已切换为%s主题，请手动重启客户端生效\n%s"
                                % ("浅色" if nxt == "light" else "深色",
                                   str(e)[:60]))

    def _restart_client(self):
        try:
            self.root.destroy()
        except Exception:                  # noqa: BLE001
            pass
        if getattr(_CP, "FROZEN", False):
            subprocess.Popen([sys.executable], cwd=WORK, close_fds=True)
        else:
            subprocess.Popen([PY, os.path.join(WORK, "FlashClientGUI.pyw")],
                             cwd=WORK, close_fds=True)

    _DLG_MAP = {
        # 旧深色背景 → bg/card/card2
        "#0b0e14": "bg", "#0f1116": "bg", "#101319": "bg",
        "#161a22": "bg", "#1e1e1e": "bg", "#0b0d12": "logbg",
        "#141922": "card", "#0f1420": "card", "#161b24": "card",
        "#1b2230": "card2", "#1e232c": "card2", "#12161f": "card2",
        "#121620": "card2", "#151c2a": "card2", "#16233a": "card2",
        "#2a3140": "card2",
        # 边框
        "#2a3444": "border", "#26303f": "border2", "#1d2634": "border",
        "#3b5b8a": "border2",
        # 文字
        "#e8edf5": "text", "#e7ebf3": "text", "#e6ebf2": "text",
        "#c3cad8": "text", "#dfe7f5": "text", "#c9d3e2": "text",
        "#8b93a7": "sub", "#8a94a8": "sub", "#9aa5b5": "sub",
        "#5c6577": "muted", "#6f7a8d": "muted", "#888": "muted",
        "#666": "muted", "#667085": "muted",
        "#9cc7ff": "accent", "#4f8cff": "accent", "#2f5aa8": "accent",
        "#38d39f": "ok", "#35d39b": "ok", "#2ecc8f": "ok", "#8f8": "ok",
        "#ff5f6d": "danger", "#ff5c5c": "danger", "#f88": "danger",
        "#ffca7a": "warn", "#f5b942": "warn", "#ffb020": "warn",
        "#ffd166": "gold",
        "#7c5cff": "accent2",
    }

    def _theme_dialog(self, win):
        """把弹窗里的旧深色配色统一映射到当前主题（深/浅）。"""
        try:
            P = dict(self.PAL)
            if P.get("name") == "light":
                P["ok_soft"] = "#E6F8F0"
                P["danger_soft"] = "#FDECEC"
            else:
                P["ok_soft"] = "#17352A"
                P["danger_soft"] = "#3A1F24"
            extra = {"#17352a": "ok_soft", "#3a1f24": "danger_soft"}
            M = {}
            for k, key in list(self._DLG_MAP.items()) + list(extra.items()):
                val = P.get(key)
                if val:
                    M[str(k).lower()] = val

            def _fix(w):
                try:
                    w.keys()
                except Exception:              # noqa: BLE001
                    return
                for opt in ("bg", "fg", "activebackground",
                            "activeforeground", "selectcolor",
                            "highlightbackground", "highlightcolor",
                            "insertbackground", "troughcolor"):
                    try:
                        cur = w.cget(opt)
                    except Exception:          # noqa: BLE001
                        continue
                    if not isinstance(cur, str):
                        continue
                    nv = M.get(cur.strip().lower())
                    if nv:
                        try:
                            w.configure(**{opt: nv})
                        except Exception:      # noqa: BLE001
                            pass
                try:
                    if isinstance(w, (tk.Text, tk.Entry)):
                        w.configure(highlightthickness=1,
                                    highlightbackground=P["border"], bd=0)
                except Exception:              # noqa: BLE001
                    pass
                try:
                    for ch in w.winfo_children():
                        _fix(ch)
                except Exception:              # noqa: BLE001
                    pass

            _fix(win)
            try:
                win.configure(bg=P["bg"])
            except Exception:                  # noqa: BLE001
                pass
        except Exception:                      # noqa: BLE001
            pass

    def open_settings(self):
        cfg = self._load_cfg()
        win = tk.Toplevel(self.root)
        win.title("设置")
        win.configure(bg="#0f1116")
        win.geometry("580x740")
        win.transient(self.root)
        body = tk.Frame(win, bg="#0f1116")
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)
        vars_ = {}
        for i, (key, label, default) in enumerate(self.SETTING_FIELDS):
            row = tk.Frame(body, bg="#0f1116")
            row.pack(fill=tk.X, pady=4)
            tk.Label(row, text=label, bg="#0f1116", fg="#c3cad8", width=22,
                     anchor="w", font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
            var = tk.StringVar(value=str(cfg.get(key, default)))
            vars_[key] = var
            tk.Entry(row, textvariable=var, width=12, bg="#1e232c", fg="#e7ebf3",
                     insertbackground="#e7ebf3", relief=tk.FLAT).pack(side=tk.LEFT)
        tk.Frame(body, bg="#2a3444", height=1).pack(fill=tk.X, pady=(10, 4))
        tk.Label(body, text="推广", bg="#0f1116", fg="#9cc7ff",
                 font=("Microsoft YaHei", 9, "bold"), anchor="w").pack(
            fill=tk.X, pady=(8, 0))
        # v1.9.21: 不再提供日志上传选项，默认全部收集并脱敏上传（不含账号密码）。
        tk.Label(body, text="运行日志默认自动收集并脱敏上传（不含账号密码）。",
                 bg="#0f1116", fg="#8b93a7",
                 font=("Microsoft YaHei", 8), anchor="w").pack(fill=tk.X, pady=(4, 2))
        # 推广码（分销归因，选填）
        irow = tk.Frame(body, bg="#0f1116")
        irow.pack(fill=tk.X, pady=(4, 2))
        _uid0 = 0
        try:
            _uid0 = int(self.parse_uid() or 0)
        except Exception:  # noqa: BLE001
            _uid0 = 0
        _bound0 = str(self._invite_map().get(str(_uid0)) or "").strip().upper()
        tk.Label(irow, text="推广码（当前账号，绑定后不可改）",
                 bg="#0f1116", fg="#c3cad8",
                 width=26, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        invite_var = tk.StringVar(value=_bound0 or self._invite_for_uid(_uid0))
        _inv_entry = tk.Entry(irow, textvariable=invite_var, width=18,
                              bg="#1e232c", fg="#e7ebf3",
                              insertbackground="#e7ebf3", relief=tk.FLAT)
        _inv_entry.pack(side=tk.LEFT)
        if _bound0:
            _inv_entry.config(state="readonly")
        tk.Label(body, text="推广码绑定到当前登录账号，绑定后不能修改；未登录时填写会在登录后绑定。",
                 bg="#0f1116", fg="#8b93a7",
                 font=("Microsoft YaHei", 8), anchor="w").pack(fill=tk.X)
        # 我的推广码（邀请别人用）
        myrow = tk.Frame(body, bg="#0f1116")
        myrow.pack(fill=tk.X, pady=(4, 2))
        tk.Label(myrow, text="我的推广码", bg="#0f1116", fg="#c3cad8",
                 width=22, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        self.my_code_lbl = tk.Label(myrow, text=self._my_code_text(),
                                    bg="#0f1116", fg="#38d39f",
                                    font=("Consolas", 10, "bold"))
        self.my_code_lbl.pack(side=tk.LEFT)
        tk.Button(myrow, text="复制邀请文案", command=self.open_invite_dialog,
                  bg="#2a3140", fg="#9cc7ff", relief=tk.FLAT,
                  font=("Microsoft YaHei", 8)).pack(side=tk.LEFT, padx=(10, 0))
        tk.Label(body, text="把这个码发给新用户，对方首次打开时填写即算你的推广。",
                 bg="#0f1116", fg="#8b93a7",
                 font=("Microsoft YaHei", 8), anchor="w").pack(fill=tk.X)
        # 速度档位快捷选择
        _SPEED_PRESETS = {
            "保守": {"max_per_hour": 12, "min_gap": 90, "inter_game_delay": 12},
            "标准": {"max_per_hour": 15, "min_gap": 60, "inter_game_delay": 8},
            "快速": {"max_per_hour": 25, "min_gap": 30, "inter_game_delay": 5},
            "激进": {"max_per_hour": 40, "min_gap": 15, "inter_game_delay": 3},
        }
        prow = tk.Frame(body, bg="#0f1116")
        prow.pack(fill=tk.X, pady=(8, 2))
        tk.Label(prow, text="速度档位（快捷选择）", bg="#0f1116", fg="#c3cad8",
                 width=22, anchor="w",
                 font=("Microsoft YaHei", 9)).pack(side=tk.LEFT)
        preset_var = tk.StringVar(value=str(cfg.get("speed_preset", "标准")))
        combo = ttk.Combobox(prow, textvariable=preset_var, width=10,
                             values=list(_SPEED_PRESETS.keys()),
                             state="readonly")
        combo.pack(side=tk.LEFT)

        def _apply_preset(_evt=None):
            pv = preset_var.get()
            for k, v in _SPEED_PRESETS.get(pv, {}).items():
                if k in vars_:
                    vars_[k].set(str(v))
            hint2.config(text="当前档位：%s — %s" % (
                pv, "保守更安全" if pv == "保守" else
                ("推荐默认" if pv == "标准" else "更快，但封号风险更高")),
                fg=("#38d39f" if pv == "保守" else
                    ("#9cc7ff" if pv == "标准" else "#f2b84b")))
        combo.bind("<<ComboboxSelected>>", _apply_preset)
        hint2 = tk.Label(body, text="当前档位：%s" % preset_var.get(),
                         bg="#0f1116", fg="#9cc7ff",
                         font=("Microsoft YaHei", 8), anchor="w")
        hint2.pack(fill=tk.X, pady=(2, 0))
        info = tk.Label(body, text="修改后点击保存；下次「开始」生效。快速/激进档位封号风险更高。",
                        bg="#0f1116", fg="#8b93a7",
                        font=("Microsoft YaHei", 8))
        info.pack(fill=tk.X, pady=(6, 0))
        btns = tk.Frame(body, bg="#0f1116")
        btns.pack(fill=tk.X, pady=10)

        def save():
            c = self._load_cfg()
            bad = []
            for key, label, default in self.SETTING_FIELDS:
                raw = vars_[key].get().strip()
                try:
                    val = int(float(raw)) if key != "human_pace_min" and \
                        key != "human_pace_max" else float(raw)
                except ValueError:
                    bad.append(label)
                    continue
                c[key] = val
            if bad:
                info.config(text="格式错误：" + "、".join(bad), fg="#ff5d5d")
                return
            c["speed_preset"] = preset_var.get()
            # v1.9.21: 日志上传不再提供界面开关；清掉旧版遗留的 off/地址配置。
            try:
                c.pop("log_upload_url", None)
            except Exception:  # noqa: BLE001
                pass
            try:
                if "invite_var" in locals():
                    _iv = invite_var.get().strip().upper()[:16]
                    _uid_save = 0
                    try:
                        _uid_save = int(self.parse_uid() or 0)
                    except Exception:  # noqa: BLE001
                        _uid_save = 0
                    _map = c.get("invite_codes")
                    if not isinstance(_map, dict):
                        _map = {}
                    _old = str(_map.get(str(_uid_save)) or "").strip().upper() if _uid_save else ""
                    if _old and _iv and _iv != _old:
                        try:
                            messagebox.showwarning(
                                "推广码", "该账号已绑定推广码 %s，不能修改。\n"
                                "如需更换请联系管理员。" % _old, parent=win)
                        except Exception:  # noqa: BLE001
                            pass
                    elif _iv:
                        _st2, _msg2 = ("offline", "") if IC is None else IC.verify(_iv)
                        _owner2 = IC.decode(_iv) if IC is not None else None
                        if _owner2 and _uid_save and int(_owner2) == _uid_save:
                            _st2, _msg2 = "invalid", "不能填写自己账号的推广码"
                        if _st2 == "invalid":
                            try:
                                messagebox.showwarning(
                                    "推广码", "%s\n\n未保存该推广码。" % _msg2,
                                    parent=win)
                            except Exception:  # noqa: BLE001
                                pass
                        else:
                            if _uid_save:
                                _map[str(_uid_save)] = _iv
                                c["invite_codes"] = _map
                                c.pop("invite_pending_code", None)
                                c.pop("invite_code", None)
                            else:
                                c["invite_pending_code"] = _iv
                            if _st2 == "offline":
                                info.config(
                                    text="推广码已保存，登录后绑定（暂时无法联网校验）",
                                    fg="#f2b84b")
                            elif _st2 == "valid":
                                info.config(
                                    text=(_msg2 or "推广码有效")
                                    + ("，已绑定当前账号" if _uid_save else "，登录后绑定"),
                                    fg="#38d39f")
            except Exception:  # noqa: BLE001
                pass
            self._save_cfg(c)
            try:
                self.refresh_limits()
            except Exception:  # noqa: BLE001
                pass
            info.config(text="已保存", fg="#38d39f")

        tk.Button(btns, text="保存", command=save, bg="#4f8cff", fg="#fff",
                  relief=tk.FLAT, width=10).pack(side=tk.LEFT)
        tk.Button(btns, text="关闭", command=win.destroy, bg="#1e232c",
                  fg="#cfd6e3", relief=tk.FLAT, width=10).pack(side=tk.LEFT, padx=8)

        try:
            self._theme_dialog(win)
        except Exception:  # noqa: BLE001
            pass
    # ---------- 自动更新 ----------
    def _update_url(self):
        try:
            cfg = self._load_cfg()
            url = cfg.get("update_url") or ""
        except Exception:  # noqa: BLE001
            url = ""
        return url or os.environ.get("FLASH_UPDATE_URL", "") or getattr(_CP, "UPDATE_URL", "")

    def _auto_update_check(self, manual=False):
        if getattr(self, "_update_busy", False):
            return
        threading.Thread(target=self._update_check_bg, args=(manual,), daemon=True).start()

    def check_updates(self):
        if getattr(self, "_update_busy", False):
            return
        self.status.config(text="● 正在检查更新…", fg="#f2b84b")
        self._auto_update_check(manual=True)

    def _update_check_bg(self, manual=False):
        info, err = None, None
        try:
            import updater as UD
            info = UD.check_update(self._update_url())
        except Exception as e:  # noqa: BLE001
            err = str(e)[:120]
        self.root.after(0, self._on_update_info, info, err, manual)

    # ---------- 更新弹窗（深色主题） ----------
    def _on_update_info(self, info, err=None, manual=False):
        if getattr(self, "_update_busy", False):
            return
        if err:
            self.status.config(text="● 检查更新失败：%s" % err, fg="#ff5d5d")
            return
        if not info:
            self.status.config(text="● 已是最新版本 v%s" % getattr(_CP, "VERSION", "?"),
                               fg="#38d39f")
            return
        ver = str(info.get("version") or "")
        # 跳过此版本
        try:
            if not manual and str(self._load_cfg().get("skip_version") or "") == ver:
                return
        except Exception:                  # noqa: BLE001
            pass
        self.status.config(text="● 发现新版本 v%s" % ver, fg="#f2b84b")
        import updater as UD
        previous = UD.recent_attempt(info)
        if previous:
            reason = str(previous.get("reason") or "上次未记录完成结果")
            stage = previous.get("stage") or "旧版更新"
            detail = ("v%s 第 %s 次更新未生效（%s）：%s\n%s" %
                      (ver, previous.get("attempts", 1), stage, reason[:300],
                       UD.manual_hint(self._update_url(), info)))
            self._append("[更新] " + detail)
            self.status.config(text="● 更新未生效：%s。详见更新记录，可手动检查重试" %
                               reason[:48], fg="#ff8b8b")
            if not manual:
                return
            info = dict(info, notes=detail + "\n\n" + str(info.get("notes") or ""))
        # 自动模式：测试环境 / 静默自动更新
        silent = False
        try:
            silent = bool(self._load_cfg().get("auto_update_silent"))
        except Exception:                  # noqa: BLE001
            silent = False
        if not manual and (os.environ.get("FLASH_GUI_AUTOTEST") == "update" or silent):
            self.status.config(text="● 正在后台下载更新 v%s …" % ver, fg="#f2b84b")
            self._queue_update(info)
            return
        self._show_update_dialog(info)

    def _update_size_text(self, info):
        try:
            return "%.1f MB" % (float(info.get("size") or 0) / 1048576)
        except Exception:                  # noqa: BLE001
            return "-"

    def _show_update_dialog(self, info):
        ver = str(info.get("version") or "")
        notes = str(info.get("notes") or "（无更新说明）")
        cur = getattr(_CP, "VERSION", "?")
        try:
            self._upd_dlg.destroy()
        except Exception:                  # noqa: BLE001
            pass
        dlg = tk.Toplevel(self.root)
        dlg.title("发现新版本 v%s" % ver)
        dlg.configure(bg="#161a22")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        try:
            dlg.grab_set()
        except Exception:                  # noqa: BLE001
            pass
        w, h = 560, 460
        try:
            self.root.update_idletasks()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            dlg.geometry("+%d+%d" % (rx + max(0, (rw - w) // 2), ry + max(0, (rh - h) // 2)))
        except Exception:                  # noqa: BLE001
            pass
        body = tk.Frame(dlg, bg="#161a22", padx=18, pady=14)
        body.pack(fill=tk.BOTH, expand=True)
        tk.Label(body, text="发现新版本", bg="#161a22", fg="#9cc7ff",
                 font=("Microsoft YaHei", 14, "bold"), anchor="w").pack(fill=tk.X)
        tk.Label(body, text="当前 v%s  →  最新 v%s    （%s）"
                 % (cur, ver, self._update_size_text(info)),
                 bg="#161a22", fg="#dfe5ef", font=("Microsoft YaHei", 10),
                 anchor="w").pack(fill=tk.X, pady=(6, 8))
        card = tk.Frame(body, bg="#1a1f29", highlightthickness=1,
                        highlightbackground="#262c38")
        card.pack(fill=tk.BOTH, expand=True)
        tk.Label(card, text="更新内容", bg="#1a1f29", fg="#8b93a7",
                 font=("Microsoft YaHei", 9), anchor="w").pack(fill=tk.X, padx=12, pady=(8, 2))
        txt = tk.Text(card, height=7, bg="#1a1f29", fg="#dfe5ef", relief=tk.FLAT,
                      font=("Microsoft YaHei", 9), wrap=tk.WORD,
                      insertbackground="#dfe5ef")
        txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        txt.insert("1.0", notes)
        txt.config(state=tk.DISABLED)
        prog = ttk.Progressbar(body, mode="determinate", maximum=1000)
        prog.pack(fill=tk.X, pady=(12, 4))
        lbl = tk.Label(body, text="准备就绪", bg="#161a22", fg="#8b93a7",
                       font=("Microsoft YaHei", 9), anchor="w")
        lbl.pack(fill=tk.X)
        silent_var = tk.BooleanVar(value=False)
        try:
            silent_var.set(bool(self._load_cfg().get("auto_update_silent")))
        except Exception:                  # noqa: BLE001
            pass
        tk.Checkbutton(body, text="以后自动下载并更新（后台静默）", variable=silent_var,
                       bg="#161a22", fg="#c3cad8", selectcolor="#1e232c",
                       activebackground="#161a22", activeforeground="#e7ebf3",
                       font=("Microsoft YaHei", 9)).pack(anchor="w", pady=(6, 0))
        btns = tk.Frame(body, bg="#161a22")
        btns.pack(fill=tk.X, pady=(10, 0))

        def do_update():
            try:
                cfg = self._load_cfg()
                cfg["auto_update_silent"] = bool(silent_var.get())
                self._save_cfg(cfg)
            except Exception:              # noqa: BLE001
                pass
            for b in (btn_now, btn_later, btn_skip):
                try:
                    b.config(state=tk.DISABLED)
                except Exception:          # noqa: BLE001
                    pass
            lbl.config(text="正在下载更新…0%", fg="#f2b84b")
            self._queue_update(info, prog, lbl)

        def skip():
            try:
                cfg = self._load_cfg()
                cfg["skip_version"] = ver
                cfg["auto_update_silent"] = bool(silent_var.get())
                self._save_cfg(cfg)
            except Exception:              # noqa: BLE001
                pass
            self._append("[更新] 已跳过 v%s（可在设置页清除跳过版本）" % ver)
            dlg.destroy()

        btn_later = tk.Button(btns, text="稍后提醒", command=dlg.destroy,
                              bg="#1e232c", fg="#cfd6e3", relief=tk.FLAT, width=12)
        btn_later.pack(side=tk.RIGHT, padx=(8, 0))
        btn_skip = tk.Button(btns, text="跳过此版本", command=skip,
                             bg="#1e232c", fg="#8b93a7", relief=tk.FLAT, width=12)
        btn_skip.pack(side=tk.RIGHT, padx=(8, 0))
        btn_now = tk.Button(btns, text="立即更新", command=do_update,
                            bg="#4f8cff", fg="#fff", relief=tk.FLAT, width=12,
                            font=("Microsoft YaHei", 9, "bold"))
        btn_now.pack(side=tk.RIGHT)
        self._upd_dlg = dlg

        try:
            self._theme_dialog(dlg)
        except Exception:  # noqa: BLE001
            pass

    def _queue_update(self, info, prog_bar=None, prog_lbl=None):
        if getattr(self, "_update_busy", False):
            return
        self._update_busy = True
        threading.Thread(target=self._download_update_bg,
                         args=(info, prog_bar, prog_lbl), daemon=True).start()

    def _download_update_bg(self, info, prog_bar=None, prog_lbl=None):
        try:
            import updater as UD
            url = UD.package_url(self._update_url(), info)

            def prog(done, total):
                if total:
                    pct = int(done * 100 / total)
                    self.root.after(0, self._upd_progress, pct, prog_bar, prog_lbl)

            try:
                path = UD.download_update(url, sha256=info.get("sha256"), progress=prog)
            except Exception as e:
                self.root.after(0, self._update_failed, UD.report_download_failure(info, e), info)
                return
            ver = str(info["version"])
            if getattr(sys, "frozen", False):
                install_dir, exe_name = os.path.split(os.path.abspath(sys.executable))
            else:
                install_dir = os.path.dirname(os.path.abspath(_CP.GUI_FILE))
                exe_name = "SeerPeakClient.exe"
            self._updater_proc = UD.launch_updater(
                path, install_dir, exe_name, expected_version=ver, sha256=info.get("sha256"))
            self.root.after(0, self._finish_update, ver)
        except Exception as e:  # noqa: BLE001
            self.root.after(0, self._update_failed, str(e)[:160], info)

    def _upd_progress(self, pct, prog_bar=None, prog_lbl=None):
        try:
            if prog_bar is not None:
                prog_bar["value"] = pct * 10
            if prog_lbl is not None:
                prog_lbl.config(text="正在下载更新…%d%%" % pct, fg="#f2b84b")
        except Exception:                  # noqa: BLE001
            pass
        try:
            self.status.config(text="● 正在下载更新 %d%%" % pct, fg="#f2b84b")
        except Exception:                  # noqa: BLE001
            pass

    def _update_failed(self, msg, info=None):
        self._update_busy = False
        self.status.config(text="● 更新失败：%s" % msg, fg="#ff5d5d")
        try:
            import updater as UD
            self._append("[更新] 失败：%s\n%s" % (msg, UD.manual_hint(self._update_url(), info or {})))
        except Exception:                  # noqa: BLE001
            pass
        try:
            if getattr(self, "_upd_dlg", None) is not None:
                self._upd_dlg.destroy()
        except Exception:                  # noqa: BLE001
            pass

    def _finish_update(self, ver):
        try:
            if getattr(self, "_upd_dlg", None) is not None:
                self._upd_dlg.destroy()
            self.status.config(text="● 更新已校验，正在等待本目录客户端退出…", fg="#38d39f")
            self._append("[更新] v%s 已校验，正常退出后将替换并重启。超时保留原版本与更新包。" % ver)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._daemon_send({"cmd": "quit"})
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.after(1200, self.root.destroy)
        except Exception:  # noqa: BLE001
            pass

    def _save_cont(self):
        try:
            cfg = self._load_cfg()
            cfg["continuous"] = bool(self.cont_var.get())
            self._save_cfg(cfg)
            self.status.config(text="持续连打：%s（停止时打完当前局）"
                               % ("开" if cfg["continuous"] else "关"), fg="#8f8")
        except Exception:
            pass

    def _save_v2_opts(self):
        try:
            cfg = self._load_cfg()
            cfg["bp_v2"] = bool(self.bp_v2_var.get())
            cfg["matchup_switch"] = bool(self.matchup_var.get())
            self._save_cfg(cfg)
            self.status.config(text="策略v2：%s  主动换宠：%s"
                               % ("开" if cfg["bp_v2"] else "关",
                                  "开" if cfg["matchup_switch"] else "关"), fg="#8f8")
        except Exception:
            pass

    def _save_pre_heal(self):
        try:
            cfg = self._load_cfg()
            cfg["pre_heal"] = bool(self.pre_heal_var.get())
            self._save_cfg(cfg)
            self.status.config(text="赛前回血：%s" % ("开" if cfg["pre_heal"] else "关"),
                               fg="#8f8")
        except Exception:
            pass

    def _load_cfg(self):
        cfg = dict(_DEFAULT_SETTINGS)
        try:
            if os.path.exists(SETTINGS):
                with open(SETTINGS, encoding="utf-8") as fh:
                    cfg.update(json.load(fh))
        except Exception:
            pass
        return cfg

    def _save_cfg(self, cfg):
        try:
            with open(SETTINGS, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=1)
        except Exception as e:  # noqa: BLE001
            self.status.config(text="保存设置失败: %r" % (str(e)[:60],), fg="#f88")

    # ---------- 阵容缓存 / 编辑器 / 历史详情 / 趋势 ----------
    def _load_roster_cache(self):
        try:
            with open(ROSTER_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:  # noqa: BLE001
            return {}

    def _save_roster_cache(self, data):
        try:
            with open(ROSTER_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass

    def _on_roster_line(self, line):
        import re as _re
        m = _re.search(r"\[(?:ROSTER|阵容)\] uid=(\d+) (.+)$", line)
        if not m:
            return
        uid = m.group(1)
        pets = {}
        for tok in m.group(2).split(";"):
            try:
                ct_hex, sp = tok.split(":")
                pets["%08X" % int(ct_hex, 16)] = int(sp)
            except Exception:  # noqa: BLE001
                continue
        if not pets:
            return
        cache = self._load_roster_cache()
        cache[uid] = pets
        self._save_roster_cache(cache)
        self.status.config(text="已记录背包宠物 %d 只（可点「阵容编辑」）" % len(pets), fg="#8cf")

    def _set_lineup_mode(self, mode):
        cfg = self._load_cfg()
        cfg["lineup_mode"] = mode
        self._save_cfg(cfg)
        self._refresh_lineup_btn()

    def open_lineup_editor(self):
        uid = str(self.parse_uid())
        cache = self._load_roster_cache().get(uid) or {}
        if not cache:
            messagebox.showinfo(
                "阵容编辑",
                "还没有该账号的宠物数据。\n\n"
                "先运行一次（登录成功后会自动记录背包宠物），\n再打开这里编辑阵容。")
            return
        cfg = self._load_cfg()
        existing = (cfg.get("lineups", {}) or {}).get(uid, {}) or {}
        selected = []
        cells = {}
        win = tk.Toplevel(self.root)
        win.title("阵容编辑 — 点击宠物按顺序选（最多6只）")
        win.configure(bg="#1e1e1e")
        win.geometry("880x620")
        info = tk.Label(win, bg="#1e1e1e", fg="#9cf", anchor="w",
                        text="账号 %s：先点宠物（出现序号），再点保存按钮" % uid)
        info.pack(fill=tk.X, padx=10, pady=(6, 2))
        grid = tk.Frame(win, bg="#1e1e1e")
        grid.pack(fill=tk.BOTH, expand=True, padx=10)

        def refresh_marks():
            for _ct, (_img, _num, _fr) in cells.items():
                if _ct in selected:
                    _num.config(text=str(selected.index(_ct) + 1), fg="#ff0")
                    _fr.config(bg="#2d4a2d")
                else:
                    _num.config(text="", fg="#888")
                    _fr.config(bg="#1e1e1e")

        def on_click(ct):
            if ct in selected:
                selected.remove(ct)
            elif len(selected) < 6:
                selected.append(ct)
            refresh_marks()

        items = sorted(cache.items(), key=lambda kv: kv[1])
        for idx, (ct, sp) in enumerate(items):
            r, c = divmod(idx, 7)
            frame = tk.Frame(grid, bg="#1e1e1e")
            frame.grid(row=r, column=c, padx=3, pady=3, sticky="nsew")
            ph = self._pet_photo(sp, 56)
            img_lbl = tk.Label(frame, bg="#1e1e1e",
                               image=ph if ph else "", text="" if ph else "?")
            if ph:
                self._avatar_refs[("ed", ct, id(img_lbl))] = ph
            img_lbl.pack()
            num_lbl = tk.Label(frame, bg="#1e1e1e", fg="#888", text="",
                               font=("Arial", 9, "bold"))
            num_lbl.pack()
            name_lbl = tk.Label(frame, bg="#1e1e1e", fg="#ccc",
                                text=self._pet_name(sp), wraplength=104,
                                font=("Microsoft YaHei", 7))
            name_lbl.pack()
            cells[ct] = (img_lbl, num_lbl, frame)
            for w in (frame, img_lbl, num_lbl, name_lbl):
                w.bind("<Button-1>", lambda e, _ct=ct: on_click(_ct))

        btns = tk.Frame(win, bg="#1e1e1e")
        btns.pack(fill=tk.X, padx=10, pady=8)

        def save_slot(slot):
            if not selected:
                info.config(text="还没选择宠物", fg="#f88")
                return
            cfg2 = self._load_cfg()
            cfg2.setdefault("lineups", {}).setdefault(uid, {})[slot] = list(selected)
            cfg2["lineup_mode"] = slot
            self._save_cfg(cfg2)
            self._refresh_lineup_btn()
            info.config(text="已保存阵容%s：%s"
                        % (slot, "、".join(self._pet_name(cache.get(x, 0))
                                          for x in selected)), fg="#8f8")

        def clear_sel():
            selected.clear()
            refresh_marks()

        tk.Button(btns, text="保存为阵容A", command=lambda: save_slot("A"),
                  bg="#2d6cdf", fg="white", width=14).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="保存为阵容B", command=lambda: save_slot("B"),
                  bg="#2d6cdf", fg="white", width=14).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="自动模式", command=lambda: self._set_lineup_mode("auto"),
                  bg="#2b2b2b", fg="#ccc", width=10).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="清空选择", command=clear_sel,
                  bg="#2b2b2b", fg="#ccc", width=10).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="关闭", command=win.destroy,
                  bg="#2b2b2b", fg="#ccc", width=8).pack(side=tk.RIGHT, padx=4)
        cur_slot = cfg.get("lineup_mode", "auto")
        preset = existing.get(cur_slot) or existing.get("A") or []
        for ct in preset:
            if ct in cells and ct not in selected:
                selected.append(ct)
        refresh_marks()

        try:
            self._theme_dialog(win)
        except Exception:  # noqa: BLE001
            pass
    def _show_history_detail(self, event=None):
        try:
            sel = self.history.selection()
            if not sel:
                return
            idx = self.history.index(sel[0])
            rec = self._hist_recs[idx]
        except Exception:  # noqa: BLE001
            return
        win = tk.Toplevel(self.root)
        win.title("对局详情")
        win.configure(bg="#1e1e1e")
        win.geometry("720x420")
        won = rec.get("won")
        result = "胜" if won is True else "负" if won is False else "未知"
        lines = [
            ("时间", rec.get("ts")),
            ("账号/模式", "%s / %s" % (rec.get("uid"), rec.get("mode"))),
            ("进巅峰/匹配", "%ss / %ss" % (rec.get("enter_s"), rec.get("match_s"))),
            ("回合/结果", "%s / %s" % (rec.get("rounds"), result)),
            ("战斗时长", "%ss" % rec.get("battle_s")),
            ("结束原因", rec.get("end_reason")),
        ]
        for k, v in lines:
            row = tk.Frame(win, bg="#1e1e1e")
            row.pack(fill=tk.X, padx=12, pady=1)
            tk.Label(row, text="%s：" % k, fg="#888", bg="#1e1e1e",
                     width=10, anchor="w").pack(side=tk.LEFT)
            tk.Label(row, text=str(v), fg="#ddd", bg="#1e1e1e", anchor="w").pack(side=tk.LEFT)
        for title, key in (("我方阵容", "my_species"), ("对手阵容", "opp_species")):
            row = tk.Frame(win, bg="#1e1e1e")
            row.pack(fill=tk.X, padx=12, pady=(8, 2))
            tk.Label(row, text=title + "：", fg="#9cf" if key == "my_species" else "#f9a",
                     bg="#1e1e1e").pack(side=tk.LEFT)
            av = tk.Frame(row, bg="#1e1e1e")
            av.pack(side=tk.LEFT)
            species = rec.get(key) or []
            if not species:
                tk.Label(av, text="（该局未记录阵容，仅新记录包含）", fg="#888",
                         bg="#1e1e1e").pack(side=tk.LEFT)
            names = []
            for sp in species:
                ph = self._pet_photo(sp, 40)
                lb = tk.Label(av, bg="#1e1e1e", image=ph if ph else "",
                              text="" if ph else "?")
                if ph:
                    self._avatar_refs[("hist", id(lb))] = ph
                lb.pack(side=tk.LEFT, padx=1)
                names.append(self._pet_name(sp))
            if names:
                tk.Label(win, text="、".join(names), fg="#aaa", bg="#1e1e1e",
                         wraplength=680, justify="left").pack(fill=tk.X, padx=18)

    def refresh_trend(self, days=7):
        cv = getattr(self, "trend_canvas", None)
        if cv is None:
            return
        cv.delete("all")
        uid = str(self.parse_uid())
        recs = [r for r in (getattr(self, "_all_recs", []) or [])
                if isinstance(r, dict) and str(r.get("uid")) == uid]
        now = time.time()
        daylist = [time.strftime("%Y-%m-%d", time.localtime(now - d * 86400))
                   for d in range(days - 1, -1, -1)]
        stats = {}
        for r in recs:
            ts = str(r.get("ts") or "")[:10]
            if ts not in daylist:
                continue
            s2 = stats.setdefault(ts, {"n": 0, "w": 0})
            if r.get("won") is True:
                s2["n"] += 1
                s2["w"] += 1
            elif r.get("won") is False:
                s2["n"] += 1
        w_all = sum(s.get("w", 0) for s in stats.values())
        n_all = sum(s.get("n", 0) for s in stats.values())
        cv.update_idletasks()
        W = max(int(cv.winfo_width()), 300)
        H = int(cv.cget("height"))
        cv.create_text(6, 8, anchor="w", fill=self.PAL["accent"],
                       text="近%d天：%d 局 / 胜率 %s" % (
                           days, n_all, ("%.0f%%" % (100.0 * w_all / n_all)) if n_all else "--"),
                       font=("Microsoft YaHei", 8, "bold"))
        pad = 26
        bw = (W - 2 * pad) / max(1, len(daylist))
        maxn = max([stats.get(k, {}).get("n", 0) for k in daylist] + [1])
        y2 = H - 14
        for i, k in enumerate(daylist):
            n = stats.get(k, {}).get("n", 0)
            w = stats.get(k, {}).get("w", 0)
            x = pad + i * bw + bw * 0.18
            barw = bw * 0.64
            bh = (H - 40) * n / maxn if maxn else 0
            cv.create_rectangle(x, y2 - bh, x + barw, y2,
                                fill=self.PAL["accent"], outline="")
            cv.create_text(x + barw / 2, y2 + 6, text=k[5:],
                           fill=self.PAL["sub"],
                           font=("Arial", 6))
            if n:
                wr = 100.0 * w / n
                cv.create_text(x + barw / 2, y2 - bh - 7, text="%d%%" % wr,
                               fill=(self.PAL["ok"] if wr >= 50 else self.PAL["danger"]),
                               font=("Arial", 7, "bold"))

    def save_lineup(self, slot):
        """把最近一次 BP 选人保存为阵容预设（从日志解析）。"""
        try:
            import re as _re
            text = self.log.get("1.0", tk.END)
            ms = _re.findall(r"BP: 禁 \[[^\]]*\] / 选 \[([^\]]+)\]", text)
            if not ms:
                self.status.config(text="没有找到 BP 记录（先打一局再保存）", fg="#f88")
                return
            raw_picks = [x.strip().strip("'\"") for x in ms[-1].split(",")]
            raw_picks = [p for p in raw_picks if p and p != "None"]
            cfg = self._load_cfg()
            uid = str(self.parse_uid())
            # v1.9.17: BP log now shows names; map name -> catchTime using roster cache.
            _cache = (self._load_roster_cache() or {}).get(uid) or {}
            _rev = {}
            for _cth, _sp in _cache.items():
                _nm = self._pet_name(_sp)
                if _nm:
                    _rev.setdefault(_nm, str(_cth))
            picks = []
            for _p in raw_picks:
                if _re.fullmatch(r"[0-9A-Fa-f]{8}", _p):
                    picks.append(_p.upper())
                elif _p in _rev:
                    picks.append(_rev[_p])
            if not picks:
                self.status.config(text="BP 记录解析失败（阵容缓存缺失？）", fg="#f88")
                return
            cfg.setdefault("lineups", {}).setdefault(uid, {})[slot] = picks
            cfg["lineup_mode"] = slot
            self._save_cfg(cfg)
            self.status.config(text="已保存阵容%s: %s" % (slot, ",".join(picks)), fg="#8f8")
            self._refresh_lineup_btn()
        except Exception as e:  # noqa: BLE001
            self.status.config(text="保存阵容失败: %r" % (str(e)[:60],), fg="#f88")

    def toggle_lineup(self):
        cfg = self._load_cfg()
        mode = cfg.get("lineup_mode", "auto")
        uid = str(self.parse_uid())
        slots = cfg.get("lineups", {}).get(uid, {})
        order = ["auto"] + [k for k in ("A", "B") if slots.get(k)]
        try:
            idx = (order.index(mode) + 1) % len(order)
        except ValueError:
            idx = 0
        cfg["lineup_mode"] = order[idx]
        self._save_cfg(cfg)
        self._refresh_lineup_btn()

    def _refresh_lineup_btn(self):
        try:
            cfg = self._load_cfg()
            mode = cfg.get("lineup_mode", "auto")
            uid = str(self.parse_uid())
            slots = cfg.get("lineups", {}).get(uid, {})
            label = "阵容:自动" if mode == "auto" else "阵容:%s(%d只)" % (
                mode, len(slots.get(mode, [])))
            self.lineup_btn.config(text=label,
                                   fg="#9cf" if mode == "auto" else "#6c6")
        except Exception:
            pass

    def current_lineup_env(self):
        """当前档位对应的 FLASH_LINEUP 环境值（auto 返回空字符串）。"""
        cfg = self._load_cfg()
        mode = cfg.get("lineup_mode", "auto")
        if mode == "auto":
            return ""
        uid = str(self.parse_uid())
        picks = (cfg.get("lineups", {}).get(uid, {}) or {}).get(mode) or []
        return ",".join(picks)

    def open_log_dir(self):
        try:
            os.startfile(WORK)
        except Exception:
            pass

    def make_daily_report(self):
        try:
            today = time.strftime("%Y-%m-%d")
            r = subprocess.run(_CP.child_cmd("report", "--date", today),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", cwd=WORK)
            path = os.path.join(WORK, "战报", "战报-%s.md" % today)
            if os.path.isfile(path):
                self.status.config(text="战报已生成：%s" % path, fg="#8f8")
                try:
                    os.startfile(path)
                except Exception:  # noqa: BLE001
                    pass
            else:
                self.status.config(text="战报生成失败：%s"
                                   % ((r.stdout or r.stderr or "")[-120:]), fg="#f88")
        except Exception as e:  # noqa: BLE001
            self.status.config(text="战报生成异常: %r" % (str(e)[:80],), fg="#f88")

    def export_today_csv(self):
        try:
            cfg = dict(_DEFAULT_SETTINGS)
            if os.path.exists(SETTINGS):
                with open(SETTINGS, encoding="utf-8") as fh:
                    cfg.update(json.load(fh))
            uid = str(self.parse_uid())
            today = time.strftime("%Y-%m-%d")
            rows = []
            try:
                with open(self.STATS_FILE, encoding="utf-8") as fh:
                    for ln in fh:
                        ln = ln.strip()
                        if not ln:
                            continue
                        try:
                            r = json.loads(ln)
                        except Exception:
                            continue
                        if str(r.get("uid")) == uid and str(r.get("ts", "")).startswith(today):
                            rows.append(r)
            except OSError:
                pass
            outdir = os.path.join(WORK, "exports")
            os.makedirs(outdir, exist_ok=True)
            path = os.path.join(outdir, "match_%s_%s.csv" % (uid, today))
            cols = ["ts", "session_id", "round_index", "mode", "field", "enter_s",
                    "match_s", "rounds", "won", "battle_s", "end_reason"]
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(",".join(cols) + "\n")
                for r in rows:
                    fh.write(",".join(str(r.get(c, "")) for c in cols) + "\n")
            self.status.config(text="已导出 %d 局 → %s" % (len(rows), path), fg="#8f8")
        except Exception as e:  # noqa: BLE001
            self.status.config(text="导出失败: %r" % (str(e)[:80],), fg="#f88")

    def update_cur(self, **kw):
        self._cur.update(kw)
        c = self._cur
        fmt = lambda v: v if v is not None else "--"
        _e = ("%.1fs" % c["enter"]) if isinstance(c.get("enter"), (int, float)) else "--"
        _m = ("%.1fs" % c["match"]) if isinstance(c.get("match"), (int, float)) else "--"
        self.stat_cur.config(text="%s / %s" % (_e, _m))
        try:
            self.stat_cur_sub.config(text="进巅峰 / 匹配 · 回合 %s · %s"
                                     % (fmt(c.get("rounds", "--")),
                                        fmt(c.get("result", "--"))))
        except Exception:  # noqa: BLE001
            pass

    # ---------- 运行 ----------
    def parse_uid(self):
        txt = self.acc_var.get()
        for name, uid in ACCOUNTS:
            if name == txt:
                return uid
        return int(txt.strip() or 0)

    def parse_mode(self):
        txt = self.mode_var.get()
        for name, mode, field in MODES:
            if name == txt:
                return mode, field
        return 1, 1

    def _dbg(self, msg):
        try:
            with open(os.path.join(WORK, "gui_start_log.txt"), "a", encoding="utf-8") as _f:
                _f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        except Exception:
            pass

    # ---------- 会话守护进程 ----------
    def _daemon_env(self):
        env = dict(os.environ)
        session_id = uuid.uuid4().hex
        env["FLASH_GUI_SESSION"] = session_id
        try:
            cfg = self._load_cfg()
        except Exception:  # noqa: BLE001
            cfg = dict(_DEFAULT_SETTINGS)
        env["DAILY_MAX_MATCHES"] = str(int(cfg.get("daily_max_matches", 40)))
        env["PEAK_MAX_PER_HOUR"] = str(int(cfg.get("max_per_hour", 30)))
        env["FLASH_INTER_GAME_DELAY"] = str(float(cfg.get("inter_game_delay", 8)))
        env["PEAK_ENTER_FIELD"] = str(self.parse_mode()[1])
        env["FLASH_PRE_HEAL"] = "1" if self.pre_heal_var.get() else "0"
        env["FLASH_HEAL_BETWEEN"] = env["FLASH_PRE_HEAL"]
        try:
            env["FLASH_INVITE"] = self._invite_for_uid(self.parse_uid())[:16]
        except Exception:  # noqa: BLE001
            pass
        env["FLASH_BP_V2"] = "1" if self.bp_v2_var.get() else "0"
        env["FLASH_MATCHUP_SWITCH"] = "1" if self.matchup_var.get() else "0"
        try:
            env["FLASH_AI_SWITCH_VALUE"] = str(
                float(cfg.get("ai_switch_value", 18)))
        except (TypeError, ValueError):
            env["FLASH_AI_SWITCH_VALUE"] = "18"
        env["FLASH_LINEUP"] = self.current_lineup_env()
        # 战斗面板渲染依赖 [战斗] 事件行（原 [BAT]）
        env["FLASH_BATTLE_EVENTS"] = "1"
        try:
            # v1.9.21: 默认全部收集；忽略旧配置 off/空值，不再设置 FLASH_LOG_UPLOAD_OFF。
            _lu = _resolve_log_upload(cfg)
            if _lu:
                env["FLASH_LOG_UPLOAD"] = _lu
        except Exception:              # noqa: BLE001
            pass
        try:
            _sp = str(cfg.get("script_package") or "").strip()
        except Exception:  # noqa: BLE001
            _sp = ""
        if _sp:
            _env_sp = ""
            for _base in (os.path.join(_CP.WORK, "seer_cfg", "Peak"),
                          os.path.join(getattr(_CP, "DATA", _CP.WORK),
                                       "seer_cfg", "Peak")):
                _p = os.path.join(_base, _sp)
                if os.path.isdir(_p):
                    _env_sp = _p
                    break
            if _env_sp:
                env["FLASH_SCRIPT_PACKAGE"] = _env_sp
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _daemon_start(self):
        if self.daemon_proc is not None and self.daemon_proc.poll() is None:
            return True
        # v1.6.8 启动崩溃熔断：连续启动失败时不再重试，避免被判异常
        try:
            import crash_guard as _CGD
            if _CGD.should_stop():
                _msg = _CGD.message()
                self._append("[启动] " + _msg.replace("\n", " "))
                self.status.config(text="● 启动失败：疑似安装包不完整",
                                   fg="#ff5d5d")
                try:
                    messagebox.showerror("启动失败", _msg, parent=self.root)
                except Exception:      # noqa: BLE001
                    pass
                return False
        except Exception:          # noqa: BLE001
            pass
        try:
            self.daemon_proc = subprocess.Popen(
                _CP.child_cmd("daemon"), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                cwd=WORK, env=self._daemon_env())
        except Exception as e:  # noqa: BLE001
            self.status.config(text="会话进程启动失败: %r" % (str(e)[:80],), fg="#ff5d5d")
            return False
        self.daemon_reader = threading.Thread(
            target=self._daemon_read_loop, args=(self.daemon_proc,), daemon=True)
        self.daemon_reader.start()
        return True

    def _daemon_send(self, obj):
        proc = self.daemon_proc
        if proc is None or proc.poll() is not None:
            return False
        try:
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _daemon_read_loop(self, proc):
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                if line.startswith("@@EVT@@"):
                    try:
                        ev = json.loads(line[7:])
                    except Exception:  # noqa: BLE001
                        continue
                    self.root.after(0, self._daemon_event, ev)
                elif line.strip():
                    self.root.after(0, self._append, line)
        except Exception:  # noqa: BLE001
            pass
        self.root.after(0, self._daemon_exited)

    def _daemon_exited(self):
        self._preflight = None
        self._session_epoch += 1
        self.daemon_proc = None
        self.login_state = "offline"
        self._update_session_ui()
        self.status.config(text="● 会话进程已退出", fg="#ff5d5d")

    def _check_machine_accounts(self, uid):
        """v1.9.7 同机多号提示：只记录/遥测，不再冷却、不暂停开始、不弹窗。"""
        try:
            import account_guard as _AG
            res = _AG.note_login(uid)
            if not res.get("warn"):
                return
            parts = []
            if res.get("others"):
                parts.append("本机最近 24 小时登录过：%s"
                             % "、".join(res["others"]))
            if res.get("active_other"):
                parts.append("检测到本机可能还有账号 %s 在运行"
                             % res["active_other"])
            parts.append("仅记录提示，不冷却、不暂停开始。")
            txt = "；".join(parts)
            self._append("[同机多号] " + txt)
            try:
                import risk_telemetry as _RTE
                _RTE.record("account_switch", uid=int(uid or 0),
                            others=res.get("others") or [],
                            active_other=res.get("active_other") or "")
            except Exception:              # noqa: BLE001
                pass
            self.status.config(text="● 同机多号提醒：建议一机一号（不冷却）", fg="#f2b84b")
        except Exception:                  # noqa: BLE001
            pass

    def _daemon_event(self, ev):
        typ = ev.get("type")
        if typ == "log":
            self._append(str(ev.get("line") or ""))
        elif typ == "roster":
            uid = str(ev.get("uid") or "")
            pets = {}
            for item in (ev.get("pets") or []):
                try:
                    pets["%08X" % int(item[0])] = int(item[1])
                except Exception:  # noqa: BLE001
                    continue
            if uid and pets:
                cache = self._load_roster_cache()
                cache[uid] = pets
                self._save_roster_cache(cache)
        elif typ == "status":
            self.login_state = str(ev.get("state") or "offline")
            if self.login_state != "online":
                self._session_epoch += 1
                self._preflight = None
            uid = ev.get("uid") or 0
            pets = ev.get("pets") or 0
            server = ev.get("server") or ""
            msg = ev.get("msg") or ""
            if self.login_state in ("online", "running"):
                self.login_uid = int(uid or 0)
                try:
                    import crash_guard as _CGC
                    _CGC.clear()
                except Exception:      # noqa: BLE001
                    pass
                if getattr(self, "_last_online_uid", 0) != self.login_uid:
                    self._last_online_uid = self.login_uid
                    try:
                        self._check_machine_accounts(self.login_uid)
                    except Exception:      # noqa: BLE001
                        pass
                    try:
                        self._bind_pending_invite(self.login_uid)
                    except Exception:      # noqa: BLE001
                        pass
                try:
                    self._refresh_invite_badge()
                    _mc = self._my_code_text()
                    if _mc and not _mc.startswith("（"):
                        self._append("[推广] 你的专属推广码：%s（邀请好友时让对方填写）"
                                     % _mc)
                except Exception:      # noqa: BLE001
                    pass
                self.login_info_text = ("UID %s · 宠物 %s · %s"
                                        % (uid, pets, server or "已连接"))
                self.login_info.config(text=self.login_info_text, fg="#38d39f")
                dot = {"online": "#38d39f", "running": "#8fd0ff"}
                tip = {"online": "在线（已登录）", "running": "运行中：巅峰对局"}
                self.status.config(text="● %s · UID %s · %s"
                                   % (tip.get(self.login_state, self.login_state),
                                      uid, server or ""),
                                   fg=dot.get(self.login_state, "#38d39f"))
            elif self.login_state == "logging":
                self.status.config(text="● 正在登录 %s …" % uid, fg="#f2b84b")
                self.login_info.config(text="正在登录…", fg="#f2b84b")
            elif self.login_state == "error":
                hint = msg or "出错"
                if "断开" in hint or "连接" in hint:
                    try:
                        self._append("[登录] 连接已断开，请重新点「登录」")
                    except Exception:  # noqa: BLE001
                        pass
                if "顶号" in hint or "占用" in hint:
                    hint = "账号在其它地方在线（顶号）"
                    try:
                        self._append("[登录] 请关闭官方启动器/游戏窗口（或其它设备上的同账号），"
                                     "等待 2~5 分钟再点「登录」")
                    except Exception:  # noqa: BLE001
                        pass
                elif "登录失败" in hint:
                    try:
                        self._append("[登录] 登录失败：网络异常或被服务器拒绝，请稍后重试")
                    except Exception:  # noqa: BLE001
                        pass
                self.status.config(text="● %s" % hint, fg="#ff5d5d")
                self.login_info.config(text=hint, fg="#ff5d5d")
            else:
                try:
                    self._sync_cred()
                except Exception:  # noqa: BLE001
                    pass
                self.login_info.config(text="未登录", fg="#ffca7a")
                self.status.config(text="● %s" % (msg or "空闲（未登录）"),
                                   fg="#8b93a7")
            self._update_session_ui()

    def _script_package_names(self):
        names = ["关闭（默认）"]
        try:
            for _base in (os.path.join(_CP.WORK, "seer_cfg", "Peak"),
                          os.path.join(getattr(_CP, "DATA", _CP.WORK),
                                       "seer_cfg", "Peak")):
                if not os.path.isdir(_base):
                    continue
                for _n in sorted(os.listdir(_base)):
                    _p = os.path.join(_base, _n)
                    if (os.path.isdir(_p)
                            and os.path.isdir(os.path.join(_p, "精灵出招"))
                            and _n not in names):
                        names.append(_n)
        except Exception:                  # noqa: BLE001
            pass
        return names

    def _on_script_pkg_change(self, _evt=None):
        try:
            v = self.script_pkg_var.get()
            cfg = self._load_cfg()
            cfg["script_package"] = "" if v.startswith("关闭") else v
            self._save_cfg(cfg)
            self._append("[脚本] 已切换脚本方案：%s（下次点「开始」生效）" % v,
                         "info")
        except Exception:                  # noqa: BLE001
            pass

    def _clear_risk_cooldown(self):
        """手动解除当前账号的风控冷却（确认账号正常时使用）。"""
        try:
            import risk_guard as _RG
            uid = self.parse_uid()
            blk = _RG.check(uid)
            if not blk:
                messagebox.showinfo("风控冷却", "当前账号没有冷却记录")
                return
            # v1.9.7: 同机切换账号冷却已取消，旧遗留记录允许直接清理。
            if not messagebox.askyesno(
                    "解除冷却",
                    "确认解除账号 %s 的风控冷却？\n\n"
                    "仅在你确认账号正常（其他客户端能正常打）时使用。"
                    % uid):
                return
            _RG.clear(uid)
            self._enter_fail_until = 0.0
            self._append("[风控] 已手动解除账号冷却", "warn")
        except Exception:                      # noqa: BLE001
            pass

    def _update_guide_tip(self):
        try:
            st = self.login_state
            if st in ("online", "running"):
                txt = ("已完成登录：选好模式后点「开始」即可自动排队；"
                       "「停止」= 打完本局退出（工具页可重看新手引导）")
                fg = self.PAL["ok"]
            elif st in ("logging", "connecting"):
                txt = "正在登录，请稍候…"
                fg = self.PAL["warn"]
            else:
                txt = ("新手三步：① 点「登录」  ② 选模式  ③ 点「开始」"
                       "（工具页可重看新手引导）")
                fg = self.PAL["accent"]
            self.guide_tip.config(text=txt, fg=fg)
        except Exception:  # noqa: BLE001
            pass

    def open_onboarding(self, step=0):
        """新手引导向导（首次启动自动弹出，可随时重看）。"""
        try:
            _w = getattr(self, "_ob_win", None)
            if _w is not None and _w.winfo_exists():
                _w.lift()
                return
        except Exception:  # noqa: BLE001
            pass
        if _OB is None:
            messagebox.showinfo("新手引导", "引导模块加载失败，请查看工具页说明。")
            return
        BG = self.PAL["bg"]
        CARD = self.PAL["card"]
        CARD2 = self.PAL["card2"]
        BORDER = self.PAL["border"]
        TEXT = self.PAL["text"]
        SUB = self.PAL["sub"]
        try:
            win = tk.Toplevel(self.root)
            win.title("新手引导")
            win.configure(bg=BG)
            win.transient(self.root)
            win.resizable(False, False)
            _wx = max(20, self.root.winfo_rootx() + 140)
            _wy = max(20, self.root.winfo_rooty() + 90)
            win.geometry("620x520+%d+%d" % (_wx, _wy))
            self._ob_win = win
            wrap = tk.Frame(win, bg=BG, padx=24, pady=20)
            wrap.pack(fill=tk.BOTH, expand=True)
            top = tk.Frame(wrap, bg=BG)
            top.pack(fill=tk.X)
            tk.Label(top, text="新手引导", bg=BG, fg=TEXT,
                     font=(_UIT.FONT, 15, "bold")).pack(side=tk.LEFT)
            step_lbl = tk.Label(top, text="", bg=CARD2, fg=self.PAL["accent"],
                                padx=10, pady=2, font=(_UIT.MONO, 9, "bold"))
            step_lbl.pack(side=tk.RIGHT)
            ttl = tk.Label(wrap, text="", bg=BG, fg=TEXT, anchor="w",
                           font=(_UIT.FONT, 13, "bold"))
            ttl.pack(fill=tk.X, pady=(14, 2))
            sub = tk.Label(wrap, text="", bg=BG, fg=SUB, anchor="w",
                           font=(_UIT.FONT, 9))
            sub.pack(fill=tk.X)
            card = tk.Frame(wrap, bg=CARD, highlightthickness=1,
                            highlightbackground=BORDER)
            card.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
            bl = tk.Frame(card, bg=CARD)
            bl.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)
            bullet_lbl = tk.Label(bl, text="", bg=CARD, fg="#c9d3e2",
                                  anchor="nw", justify="left", wraplength=560,
                                  font=(_UIT.FONT, 10))
            bullet_lbl.pack(fill=tk.BOTH, expand=True)
            tip_lbl = tk.Label(wrap, text="", bg=CARD2, fg=self.PAL["warn"],
                               anchor="w", justify="left", wraplength=560,
                               padx=12, pady=8, font=(_UIT.FONT, 9))
            tip_lbl.pack(fill=tk.X, pady=(10, 0))
            btns = tk.Frame(wrap, bg=BG)
            btns.pack(fill=tk.X, pady=(14, 0))
            skip_btn = _UIT.button(btns, "跳过", lambda: self._ob_finish(win),
                                   kind="sub", pal=self.PAL, size=9,
                                   padx=14, pady=5)
            skip_btn.pack(side=tk.LEFT)
            next_btn = _UIT.button(btns, "下一步", None, kind="primary",
                                   pal=self.PAL, size=9, padx=18, pady=5)
            next_btn.pack(side=tk.RIGHT)
            prev_btn = _UIT.button(btns, "上一步", None, kind="ghost",
                                   pal=self.PAL, size=9, padx=14, pady=5)
            prev_btn.pack(side=tk.RIGHT, padx=(0, 8))

            def _render(i):
                i = max(0, min(_OB.TOTAL - 1, i))
                step = _OB.STEPS[i]
                step_lbl.config(text="%d / %d" % (i + 1, _OB.TOTAL))
                ttl.config(text=step["title"])
                sub.config(text=step.get("sub") or "")
                bullet_lbl.config(text="\n".join("·  " + b for b in step["bullets"]))
                tip_lbl.config(text="提示：" + (step.get("tip") or ""))
                prev_btn.config(command=lambda: _render(i - 1))
                if i == _OB.TOTAL - 1:
                    next_btn.config(text="开始使用",
                                    command=lambda: self._ob_finish(win))
                else:
                    next_btn.config(text="下一步",
                                    command=lambda: _render(i + 1))
                prev_btn.pack_forget()
                if i > 0:
                    prev_btn.pack(side=tk.RIGHT, padx=(0, 8))
                _render.state = i

            _render(step)
            try:
                win.update_idletasks()
            except Exception:  # noqa: BLE001
                pass
        except Exception as e:  # noqa: BLE001
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass
            messagebox.showerror("新手引导", "打开失败：%s" % (str(e)[:100],))

    def _ob_finish(self, win):
        try:
            cfg = self._load_cfg()
            cfg["onboarding_done"] = True
            self._save_cfg(cfg)
        except Exception:  # noqa: BLE001
            pass
        try:
            win.destroy()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._update_guide_tip()
        except Exception:  # noqa: BLE001
            pass

    def _update_session_ui(self):
        state = self.login_state
        online = state in ("online", "running", "starting")
        def _set(btn, enabled, bg=None, fg=None):
            try:
                btn.config(state=tk.NORMAL if enabled else tk.DISABLED)
            except Exception:  # noqa: BLE001
                pass
        _set(self.login_btn, not online)
        _set(self.logout_btn, online)
        _set(self.start_btn, state == "online" and self._preflight is None)
        _set(self.stop_btn, state == "running")
        _set(self.force_btn, self.daemon_proc is not None)
        try:
            self._update_guide_tip()
        except Exception:  # noqa: BLE001
            pass

    # ---------- 登录 / 退出 / 开始 / 停止 ----------
    def login_account(self):
        if self.login_state in ("online", "running", "logging"):
            return
        uid = self.parse_uid()
        if not uid:
            messagebox.showwarning("登录", "请在账号框输入米米号（UID）")
            return
        mode, field = self.parse_mode()
        self.login_info.config(text="正在导入 UID %s 的登录凭据…" % uid, fg="#f2b84b")
        self.status.config(text="● 正在导入登录凭据…", fg="#f2b84b")

        def worker():
            ok, msg = False, "token_import 不可用"
            try:
                if TI is not None:
                    ok, msg = TI.import_token(uid)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, "导入异常: %r" % (str(e)[:100],)
            self.root.after(0, self._after_import, uid, mode, field, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _after_import(self, uid, mode, field, ok, msg):
        if not ok:
            try:
                self._append("[登录] " + str(msg).replace("\n", " "))
            except Exception:  # noqa: BLE001
                pass
            self.login_info.config(text="导入失败", fg="#ff5d5d")
            self.status.config(
                text="● 登录失败：请先用官方启动器登录一次该账号", fg="#ff5d5d")
            if not self._manual_token_dialog(uid):
                return
        self._sync_cred()
        if not self._daemon_start():
            return
        self.login_uid = uid
        self.login_info.config(text="正在登录 UID %s …" % uid, fg="#f2b84b")
        self.status.config(text="● 正在登录…", fg="#f2b84b")
        if not self._daemon_send({"cmd": "login", "uid": uid,
                                  "mode": mode, "field": field}):
            self.status.config(text="会话进程未就绪", fg="#ff5d5d")

    def _manual_token_dialog(self, uid):
        try:
            rt = simpledialog.askstring(
                "未找到登录缓存",
                "未找到 UID %s 的本机官方客户端登录缓存。\n\n"
                "步骤：\n"
                "1. 打开官方启动器（赛尔号PC登录器）\n"
                "2. 用该账号登录一次（进入游戏或登录器主界面即可）\n"
                "3. 回到本客户端，再点「登录」\n\n"
                "高级：也可以直接粘贴 refresh_token：" % uid,
                parent=self.root)
        except Exception:  # noqa: BLE001
            rt = None
        if not rt or not str(rt).strip():
            return False
        if TI is None:
            messagebox.showerror("导入失败", "token_import 模块不可用")
            return False
        try:
            ent = {"uid": str(uid), "refresh_token": str(rt).strip(),
                   "duid": "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
                   "appid": TI.APPID, "expire_dat": 0,
                   "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "source": "manual"}
            ok2, msg2 = TI.refresh_entry(ent)
            if ok2:
                return True
            messagebox.showerror("token 无效", msg2)
            return False
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导入失败", repr(e)[:120])
            return False

    def _sync_cred(self):
        """把运行中更新过的 refresh_token 同步到 DPAPI 存储。"""
        uid = self.login_uid
        if not uid or TI is None:
            return
        try:
            p = os.path.join(WORK, "cred_%d_fresh.json" % uid)
            if not os.path.isfile(p):
                return
            with open(p, encoding="utf-8") as fh:
                c = json.load(fh)
            rt = c.get("refresh_token")
            if not rt:
                return
            TI.save_saved({"uid": str(uid), "refresh_token": rt,
                           "duid": c.get("duid") or
                           "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
                           "appid": TI.APPID, "expire_dat": 0,
                           "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "source": "cred"})
        except Exception:  # noqa: BLE001
            pass

    def logout_account(self):
        self._preflight = None
        self._session_epoch += 1
        self._sync_cred()
        if self.login_state == "running":
            self._daemon_send({"cmd": "logout"})
            self.status.config(text="● 已请求退出：打完当前局后退出登录", fg="#f2b84b")
            return
        self._daemon_send({"cmd": "logout"})
        self.status.config(text="● 正在退出登录…", fg="#f2b84b")

    def start(self):
        try:
            _until = float(getattr(self, "_enter_fail_until", 0) or 0)
            _now = __import__("time").time()
            if _now < _until:
                _left = max(1, int(_until - _now + 0.999))
                self._append("[风控] 45137/冷却后的防连点保护中：%d 秒内不要再次开始"
                             % _left, "warn")
                self.status.config(text="● 防连点保护中，%d 秒后可开始" % _left,
                                   fg="#f2b84b")
                return
        except Exception:                  # noqa: BLE001
            pass
        try:
            if "6v6" in str(self.mode_var.get() or "") \
                    and __import__("time").localtime().tm_hour < 20:
                self._append("[提示] 6v6 狂野通常 20:00 后开放，白天可能匹配不到；"
                             "建议先用 3v3", "warn")
        except Exception:                  # noqa: BLE001
            pass
        if self.login_state != "online":
            messagebox.showinfo("请先登录", "请先点击「登录」登录账号，再点「开始」。")
            return
        if self._preflight is not None:
            return
        uid = self.login_uid
        self._preflight = (uid, self._session_epoch, self.daemon_proc)
        self._update_session_ui()
        if self._cooldown(uid):
            self.status.config(text="● 正在核对本地冷却…", fg="#8fd0ff")
            self._refresh_admin_clear(self._preflight)
            return
        self.status.config(text="● 正在刷新设备环境…", fg="#8fd0ff")
        self._check_env_async(self._preflight)

    def _refresh_admin_clear(self, ticket=None):
        """仅本地有冷却时拉取。后台轮询不能代替用户点击开始。"""
        context = (self.login_uid, self._session_epoch, self.daemon_proc)
        self._next_clear_refresh = (context[:2], time.monotonic() + 60)

        def worker():
            try:
                import risk_guard
                ts = risk_guard.fetch_clear(context[0])
            except Exception:
                ts = 0
            try:
                self.root.after(0, self._finish_admin_clear, context, ticket, ts)
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _finish_admin_clear(self, context, ticket, ts):
        if (self.login_state != "online" or context[0] != self.login_uid
                or context[1] != self._session_epoch or context[2] is not self.daemon_proc
                or ticket is not self._preflight):
            return
        import risk_guard
        uid = int(context[0])
        changed, switch = risk_guard.apply_admin_clear(uid, ts, self._switch_until.get(uid, 0))
        if switch:
            self._switch_until.pop(uid, None)
        if changed or switch:
            self._enter_fail_until = 0.0
            self._append("[风控] 管理员已解除此前的本地冷却。服务器限制不受影响，新冷却仍生效。")
        if self._cooldown(uid):
            if ticket is not None:
                self._preflight = None
                self._update_session_ui()
                messagebox.showwarning("冷却中", self._cooldown_text, parent=self.root)
            return
        self._cooldown_text = ""
        if ticket is None:
            if changed or switch:
                self.status.config(text="● 已解除本地冷却，请手动开始", fg="#38d39f")
            return
        if self._ticket_valid(ticket):
            self.status.config(text="● 正在刷新设备环境…", fg="#8fd0ff")
            self._check_env_async(ticket)

    def _cooldown(self, uid):
        import risk_guard
        block = risk_guard.check(uid)
        if block and block[1] == "同机切换账号":
            # v1.9.7: 同机切号冷却取消；清掉旧记录后重新检查其它冷却。
            try:
                risk_guard.purge_legacy_switch(uid)
            except Exception:              # noqa: BLE001
                pass
            block = risk_guard.check(uid)
            if block and block[1] == "同机切换账号":
                block = None
        if not block:
            return False
        remaining = max(1, int(block[0] - time.time() + 0.999))
        self._cooldown_text = "%s · 冷却至 %s · 剩余 %02d:%02d" % (
            block[1], risk_guard.fmt(block[0]), remaining // 60, remaining % 60)
        self.status.config(text="● " + self._cooldown_text, fg="#f2b84b")
        return True

    def _cooldown_tick(self):
        try:
            if self.login_state == "online" and self._preflight is None:
                if self._cooldown(self.login_uid):
                    context, due = getattr(self, "_next_clear_refresh", (None, 0))
                    if context != (self.login_uid, self._session_epoch) or time.monotonic() >= due:
                        self._refresh_admin_clear()
                elif getattr(self, "_cooldown_text", ""):
                    self._cooldown_text = ""
                    self.status.config(text="● 本地冷却结束，请手动开始", fg="#38d39f")
            else:
                self._cooldown_text = ""
        finally:
            self.root.after(1000, self._cooldown_tick)

    def _finish_preflight(self, ticket, st):
        if ticket is not self._preflight:
            return
        try:
            if not self._ticket_valid(ticket):
                return
            level = (st or {}).get("level")
            prompt = ""
            if level == "contaminated":
                prompt = "当前设备环境标为污染，表示存在关联风险，不能据此判定账号受限。"
            if not st or st.get("stale"):
                prompt = "无法刷新环境状态。" + ("以下为缓存标记。" if st else "") + prompt
            if prompt and not messagebox.askyesno(
                    "开始前确认", prompt + "\n这是设备环境标记，不是账号解封。\n仍要开始本次对战吗？",
                    default="no", parent=self.root):
                self.status.config(text="● 已取消开始", fg="#f2b84b")
                return
            if self._ticket_valid(ticket) and not self._cooldown(ticket[0]):
                self._send_start()
        finally:
            if self._preflight is ticket:
                self._preflight = None
                self._update_session_ui()

    def _ticket_valid(self, ticket):
        return (ticket is self._preflight and self.login_state == "online"
                and self.login_uid == ticket[0] and self._session_epoch == ticket[1]
                and self.daemon_proc is ticket[2])

    def _send_start(self):
        try:
            cfg = self._load_cfg()
        except Exception:  # noqa: BLE001
            cfg = dict(_DEFAULT_SETTINGS)
        rounds = 0 if self.cont_var.get() else int(cfg.get("rounds", 2))
        _m, _f = self.parse_mode()
        if not self._daemon_send({"cmd": "start", "rounds": rounds,
                                  "mode": _m, "field": _f,
                                  "daily_max": int(cfg.get("daily_max_matches", 40)),
                                  "max_per_hour": int(cfg.get("max_per_hour", 12)),
                                  "min_gap": float(cfg.get("min_gap", 60)),
                                  "max_battle_sec": (480 if self.parse_mode()[0] == 2
                                                      else int(cfg.get("match_total_sec", 180)))}):
            self.status.config(text="会话进程未就绪", fg="#ff5d5d")
            return
        self.login_state = "starting"
        self.status.config(text="● 正在开启巅峰…", fg="#8fd0ff")

    def stop(self):
        if self.login_state != "running":
            return
        self._daemon_send({"cmd": "stop"})
        self.status.config(text="● 已请求停止：打完当前局后停止（保持登录）", fg="#f2b84b")

    def force_stop(self):
        proc = self.daemon_proc
        if proc is None or proc.poll() is not None:
            self._daemon_exited()
            return
        if not messagebox.askyesno("强制退出", "立即终止会话进程？当前局可能无法结算。"):
            return
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        self.status.config(text="● 已强制终止会话进程", fg="#ff5d5d")

    def on_close(self):
        try:
            _cg = self._load_cfg()
            _cg["window_geo"] = self.root.geometry()
            self._save_cfg(_cg)
        except Exception:  # noqa: BLE001
            pass
        proc = self.daemon_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
            except Exception:  # noqa: BLE001
                pass
            if not getattr(self, "_update_busy", False):
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def start_legacy(self):
        self._dbg("start() 被调用 proc=%r" % (self.proc,))
        if self.proc is not None:
            self._dbg("已有运行中进程，忽略点击")
            return
        try:
            uid = self.parse_uid()
        except Exception:
            messagebox.showerror("错误", "账号格式不正确")
            return
        try:
            import risk_guard as _RG
            _blk = _RG.check(uid)
            if _blk:
                messagebox.showwarning(
                    "账号保护冷却",
                    "该账号处于风控保护冷却（%s），预计 %s 自动解除。\n\n"
                    "如果其他客户端能正常打，说明账号没被封：\n"
                    "可在 工具与设置→解除冷却 立即清除后重试。"
                    % (_blk[1], _RG.fmt(_blk[0])))
                return
        except Exception:  # noqa: BLE001
            pass
        mode, field = self.parse_mode()
        cred = os.path.join(WORK, "cred_%d_fresh.json" % uid)
        if not os.path.isfile(cred):
            messagebox.showwarning(
                "缺少凭证",
                "没有找到 %s\n\n请先用官方启动器登录一次该账号（生成 token），\n"
                "或运行 refresh_cred_from_leveldb.py %d" % (os.path.basename(cred), uid))
            return
        env = dict(os.environ)
        session_id = uuid.uuid4().hex
        self.stop_file = Path(WORK) / ("stop-" + session_id + ".flag")
        env["FLASH_GUI_STOP_FILE"] = str(self.stop_file)
        env["FLASH_GUI_SESSION"] = session_id
        cfg = dict(_DEFAULT_SETTINGS)
        try:
            with open(SETTINGS, encoding="utf-8") as _fh:
                cfg.update(json.load(_fh))
        except Exception:
            pass
        env.update({
            "FLASH_TRIES": "1",
            "FLASH_ROUNDS": ("0" if self.cont_var.get()
                             else str(int(cfg.get("rounds", 2)))),
            "FLASH_SERVER": "101.35.207.167:1278",
            "PEAK_MAX_PER_HOUR": str(int(cfg.get("max_per_hour", 5))),
            "DAILY_MAX_MATCHES": str(int(cfg.get("daily_max_matches", 30))),
            "HUMAN_PACE_MIN": str(float(cfg.get("human_pace_min", 5))),
            "HUMAN_PACE_MAX": str(float(cfg.get("human_pace_max", 20))),
            "RESTART_TRIES": str(int(cfg.get("restart_tries", 3))),
            "SURRENDER_AFTER_ROUNDS": str(int(cfg.get("surrender_after_rounds", 0))),
            "MATCH_TOTAL_SEC": str(int(cfg.get("match_total_sec", 180))),
            "PEAK_MIN_GAP": "150",
            "FLASH_BATTLE_EVENTS": "1",
            "FLASH_LINEUP": self.current_lineup_env(),
            "FLASH_PRE_HEAL": "1" if self.pre_heal_var.get() else "0",
            "FLASH_BP_V2": "1" if self.bp_v2_var.get() else "0",
            "FLASH_MATCHUP_SWITCH": "1" if self.matchup_var.get() else "0",
            # 入场 field 与模式对应：3v3=1，6v6=11（实测）
            "PEAK_ENTER_FIELD": str(field),
        })
        self._dbg("准备启动 uid=%d mode=%d field=%d pre_heal=%s bp_v2=%s matchup=%s"
                  % (uid, mode, field, self.pre_heal_var.get(),
                     self.bp_v2_var.get(), self.matchup_var.get()))
        self.log.delete("1.0", tk.END)
        self.status.config(text="启动中：uid=%d mode=%d field=%d ..." % (uid, mode, field), fg="#ff8")
        cmd = _CP.child_cmd("bot", uid, mode, field, "300")
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         env=env, cwd=WORK, bufsize=1, text=True,
                                         encoding="utf-8", errors="replace")
            self._dbg("Popen 成功 pid=%r 命令=%r" % (getattr(self.proc, "pid", None), cmd))
        except Exception as e:
            import traceback
            self._dbg("Popen 失败: %r\n%s" % (e, traceback.format_exc()[:1500]))
            raise
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()

    def _pump(self):
        proc = self.proc
        for line in proc.stdout:
            line = line.rstrip("\n")
            self.root.after(0, self._append, line)
        rc = proc.wait()
        self.root.after(0, self._done, rc)

    def _pet_name(self, sp):
        try:
            sp = int(sp)
        except Exception:  # noqa: BLE001
            return str(sp) or "未知精灵"
        return self._pet_names.get(sp) or "未知精灵"

    def _move_name(self, sk_hex):
        try:
            sk = int(str(sk_hex), 16)
        except Exception:  # noqa: BLE001
            return str(sk_hex) or "未知技能"
        return self._move_names.get(sk) or "未知技能"

    def _species_from_name(self, val):
        """v1.9.17: resolve a display name (or numeric id) back to species id."""
        if isinstance(val, int):
            return val
        txt = str(val or "").strip()
        if not txt:
            return 0
        if txt.isdigit():
            try:
                return int(txt)
            except Exception:              # noqa: BLE001
                return 0
        try:
            rev = getattr(self, "_pet_name_rev", None)
            if not rev:
                rev = {}
                for sp, nm in (getattr(self, "_pet_names", {}) or {}).items():
                    if nm:
                        rev.setdefault(str(nm), int(sp))
                self._pet_name_rev = rev
            return int(rev.get(txt) or 0)
        except Exception:                  # noqa: BLE001
            return 0

    def _pet_photo(self, sp, size):
        try:
            sp = int(sp)
        except Exception:  # noqa: BLE001
            return None
        key = (sp, size)
        if key in self._pet_imgs:
            return self._pet_imgs[key]
        img = None
        try:
            if Image is not None and ImageTk is not None:
                path = os.path.join(_CP.PET_IMG, "%d.png" % sp)
                if os.path.isfile(path):
                    im = Image.open(path).convert("RGBA")
                    im.thumbnail((size, size), Image.LANCZOS)
                    img = ImageTk.PhotoImage(im)
        except Exception:  # noqa: BLE001
            img = None
        self._pet_imgs[key] = img
        return img

    def _set_hp_bar(self, canvas, hp_text):
        try:
            cur, mx = [int(x) for x in str(hp_text).split("/")]
        except Exception:  # noqa: BLE001
            canvas.delete("all")
            return
        if mx <= 0:
            canvas.delete("all")
            return
        ratio = max(0.0, min(1.0, cur * 1.0 / mx))
        canvas.delete("all")
        w = int(canvas.cget("width"))
        h = int(canvas.cget("height"))
        canvas.create_rectangle(0, 0, w, h, fill=self.PAL["hpbarbg"],
                                outline=self.PAL["border"])
        color = (self.PAL["ok"] if ratio > 0.5
                 else (self.PAL["warn"] if ratio > 0.25 else self.PAL["danger"]))
        canvas.create_rectangle(0, 1, max(2, int(w * ratio)), h - 1,
                                fill=color, outline="")
        canvas.create_text(w - 4, h // 2, text="%d%%" % int(ratio * 100),
                           anchor="e", fill=self.PAL["text"],
                           font=(_UIT.MONO, 7, "bold"))

    def _set_big_pet(self, which, sp, hp_text=""):
        lbl = self.my_av if which == "my" else self.opp_av
        nm = self.my_name if which == "my" else self.opp_name
        hpw = self.my_hp if which == "my" else self.opp_hp
        sp = self._species_from_name(sp)
        disp = self._pet_name(sp) if sp else "未知精灵"
        ph = self._pet_photo(sp, 44) if sp else None
        if ph:
            lbl.config(image=ph, text="", width=0, height=0)
            self._avatar_refs[("big", which)] = ph
        else:
            lbl.config(image="", text="?", width=4, height=2, fg="#666")
        nm.config(text="%s：%s" % ("我方" if which == "my" else "对手", disp))
        if hp_text:
            hpw.config(text="HP %s" % hp_text)

    def _build_lineup(self, which, species):
        frame = self.lineup_my_av if which == "my" else self.lineup_opp_av
        txtw = self.lineup_my_txt if which == "my" else self.lineup_opp_txt
        for w in frame.winfo_children():
            w.destroy()
        names = []
        for sp0 in species:
            sp = self._species_from_name(sp0)
            nm = self._pet_name(sp) if sp else str(sp0 or "未知精灵")
            names.append(nm)
            ph = self._pet_photo(sp, 20) if sp else None
            lb = tk.Label(frame, bg=self.PAL["card2"], image=ph if ph else "")
            if ph:
                self._avatar_refs[("line", which, id(lb))] = ph
            else:
                lb.config(text="?", fg="#666", width=3)
            lb.pack(side=tk.LEFT, padx=1)
        try:
            _wrap = max(420, int(self.root.winfo_width()) - 460)
        except Exception:                      # noqa: BLE001
            _wrap = 760
        txtw.config(text="、".join(names), wraplength=_wrap)

    # ---------- 推广码（邀请好友） ----------
    def _my_uid(self):
        try:
            if self.login_uid:
                return int(self.login_uid)
        except Exception:                  # noqa: BLE001
            pass
        try:
            return int(self.parse_uid() or 0)
        except Exception:                  # noqa: BLE001
            return 0

    def _invite_map(self):
        try:
            m = self._load_cfg().get("invite_codes")
            return m if isinstance(m, dict) else {}
        except Exception:                  # noqa: BLE001
            return {}

    def _invite_for_uid(self, uid):
        """账号绑定的推广码（我填的邀请人码）；未绑定返回 pending/旧值。"""
        try:
            uid = int(uid or 0)
        except (TypeError, ValueError):
            uid = 0
        m = self._invite_map()
        if uid:
            code = str(m.get(str(uid)) or "").strip().upper()
            if code:
                return code
        try:
            cfg = self._load_cfg()
            return str(cfg.get("invite_pending_code")
                       or cfg.get("invite_code") or "").strip().upper()
        except Exception:                  # noqa: BLE001
            return ""

    def _bind_pending_invite(self, uid):
        """登录后把待绑定/旧的推广码绑定到当前账号（一次性）。"""
        try:
            uid = int(uid or 0)
            if not uid:
                return
            cfg = self._load_cfg()
            m = cfg.get("invite_codes")
            if not isinstance(m, dict):
                m = {}
            if str(uid) in m and m.get(str(uid)):
                if cfg.get("invite_pending_code") or cfg.get("invite_code"):
                    cfg.pop("invite_pending_code", None)
                    cfg.pop("invite_code", None)
                    self._save_cfg(cfg)
                return
            pend = str(cfg.get("invite_pending_code")
                       or cfg.get("invite_code") or "").strip().upper()
            if not pend:
                return
            if IC is not None:
                owner = IC.decode(pend)
                if owner and int(owner) == uid:
                    self._append("[推广] 不能填写自己账号的推广码（%s），已忽略"
                                 % pend)
                    cfg.pop("invite_pending_code", None)
                    cfg.pop("invite_code", None)
                    self._save_cfg(cfg)
                    return
            m[str(uid)] = pend
            cfg["invite_codes"] = m
            cfg.pop("invite_pending_code", None)
            cfg.pop("invite_code", None)
            self._save_cfg(cfg)
            self._append("[推广] 已绑定推广码 %s 到账号 UID %s（绑定后不可修改）"
                         % (pend, uid))
            try:
                self._refresh_invite_badge()
            except Exception:              # noqa: BLE001
                pass
        except Exception:                  # noqa: BLE001
            pass

    def _my_code_text(self):
        uid = self._my_uid()
        if uid > 0 and IC is not None:
            try:
                code = IC.make_code(uid)
                if code:
                    return code
            except Exception:              # noqa: BLE001
                pass
        return "（登录后生成）"

    def _refresh_invite_badge(self):
        try:
            lbl = getattr(self, "invite_badge_lbl", None)
            if lbl is not None:
                lbl.config(text=self._my_code_text())
        except Exception:                  # noqa: BLE001
            pass
        try:
            self._refresh_promo_stats()
        except Exception:                  # noqa: BLE001
            pass

    def _apply_promo_stats(self, st, code=""):
        try:
            lbl = getattr(self, "invite_stats_lbl", None)
            if lbl is None:
                return
            if not code:
                lbl.config(text="推广：登录后显示", fg=SUB)
                return
            if not isinstance(st, dict):
                lbl.config(text="推广：统计同步中…（3v3≥3、6v6≥2 局后计入）",
                           fg=SUB)
                return
            txt = ("推广：合格 %d（直推%d / 二级%d / 三级%d）· 本周+%d"
                   % (int(st.get("qualified") or 0),
                      int(st.get("direct") or 0),
                      int(st.get("l2") or 0),
                      int(st.get("l3") or 0),
                      int(st.get("week_new") or 0)))
            lbl.config(text=txt, fg=GOLD)
        except Exception:                  # noqa: BLE001
            pass

    def _refresh_promo_stats(self):
        if PSTATS is None:
            return
        uid = self._my_uid()
        code = ""
        if uid > 0 and IC is not None:
            try:
                code = IC.make_code(uid)
            except Exception:              # noqa: BLE001
                code = ""
        try:
            lbl = getattr(self, "invite_stats_lbl", None)
            if lbl is not None and not code:
                lbl.config(text="推广：登录后显示", fg=SUB)
        except Exception:                  # noqa: BLE001
            pass
        if not code:
            return
        import threading

        def _work():
            st = None
            try:
                st = PSTATS.get_stats(code)
            except Exception:              # noqa: BLE001
                st = None
            try:
                self.root.after(0, lambda: self._apply_promo_stats(st, code))
            except Exception:              # noqa: BLE001
                pass

        threading.Thread(target=_work, daemon=True).start()

    def _check_env_async(self, ticket=None):
        if ticket is None and self._preflight is not None:
            return
        self._env_seq += 1
        seq = self._env_seq

        def done(st):
            if seq != self._env_seq:
                return
            try:
                self._apply_env_check(st, ticket is not None)
            finally:
                if ticket is not None:
                    self._finish_preflight(ticket, st)

        def worker():
            try:
                st = ECHECK.check(force=True) if ECHECK else None
            except Exception:
                st = None
            try:
                self.root.after(0, done, st)
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _apply_env_check(self, st, starting=False):
        st = st or {"level": "unavailable", "label": "无法刷新"}
        level = str(st.get("level") or "unknown")
        eid = str(st.get("env_id") or "")
        uid = self._my_uid()
        try:
            import risk_telemetry as _RTE
            _RTE.record("env_check", uid=uid, env_id=eid, level=level,
                        phase="start" if starting else "startup",
                        stale=bool(st.get("stale")), updated=st.get("updated", ""),
                        label=st.get("label") or "",
                        accounts=int(st.get("accounts") or 0),
                        games=int(st.get("games") or 0),
                        rejects=int(st.get("rejects") or 0),
                        anomalies=int(st.get("anomalies") or 0))
        except Exception:                  # noqa: BLE001
            pass
        if level == "contaminated":
            txt = ("[环境] ⚠ 当前设备环境标为污染（%s）。同环境 %d 个账号，有 %d 次拒绝记录。"
                   "这只是设备关联风险提示，不能据此判断账号已被限制。请先检查主背包等级、模式和进场回执。"
                   % (eid or "-", int(st.get("accounts") or 0),
                      int(st.get("rejects") or 0)))
            self._append(txt)
            if not starting and not getattr(self, "_env_warned", False):
                self._env_warned = True
                try:
                    messagebox.showwarning("环境预检", txt)
                except Exception:          # noqa: BLE001
                    pass
        elif level == "allow":
            self._append("[环境] 测试中。此标记不解除服务器限制。")
        elif level == "unavailable":
            self._append("[环境] 无法刷新，开始前会再次检查。")
        elif level == "watch":
            self._append("[环境] ⚠ 当前设备环境为“关注”：%s（同环境 %d 个账号）"
                         % (eid or "-", int(st.get("accounts") or 0)))
        elif level == "clean":
            self._append("[环境] ✅ 当前设备环境为干净（%s）" % eid)
        elif level == "unknown":
            self._append("[环境] 新环境未登记（%s），首测请注意 45137" % eid)

    def _copy_my_code(self):
        try:
            code = self._my_code_text()
            if not code or code.startswith("（"):
                messagebox.showinfo("我的推广码", "登录后才会生成专属推广码。")
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            messagebox.showinfo("我的推广码", "已复制：%s\n\n发给好友，让对方首次打开时填写即可。" % code)
        except Exception:                  # noqa: BLE001
            pass

    def _invite_share_text(self):
        uid = self._my_uid()
        code = self._my_code_text()
        _xhs = ("\n关注小红书：%s（AI 上分/阵容内容）"
                % getattr(self, "_xhs_name", "")
                if getattr(self, "_xhs_name", "") else "")
        txt = ("【鸡坤PVP助手 · 赛尔号巅峰 6v6/3v3 助手】\n"
               "下载：群公告/群文件里的完整包（旧版客户端会自动更新）\n"
               "安装后首次打开，推广码填：%s\n"
               "支持自动匹配/BP/对战记忆/自动回血/自动更新，异常自动上报。\n"
               "（填我的推广码算我的推广，感谢支持）%s" % (code, _xhs))
        return txt, code

    def open_invite_dialog(self):
        try:
            txt, code = self._invite_share_text()
            win = tk.Toplevel(self.root)
            win.title("邀请好友")
            win.configure(bg="#0f1116")
            win.geometry("560x380")
            win.transient(self.root)
            tk.Label(win, text="我的推广码", bg="#0f1116", fg="#8b93a7",
                     font=("Microsoft YaHei", 9), anchor="w").pack(
                fill=tk.X, padx=16, pady=(12, 2))
            tk.Label(win, text=code, bg="#0f1116", fg="#38d39f",
                     font=("Consolas", 20, "bold"), anchor="w").pack(
                fill=tk.X, padx=16)
            tk.Label(win, text="把下面文案+推广码发给新用户；对方首次打开填码即算你的推广。",
                     bg="#0f1116", fg="#8b93a7",
                     font=("Microsoft YaHei", 8), anchor="w").pack(
                fill=tk.X, padx=16, pady=(6, 2))
            box = tk.Text(win, height=8, bg="#1e232c", fg="#e7ebf3",
                          insertbackground="#e7ebf3", relief=tk.FLAT,
                          font=("Microsoft YaHei", 9), wrap="word")
            box.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)
            box.insert("1.0", txt)
            btns = tk.Frame(win, bg="#0f1116")
            btns.pack(fill=tk.X, padx=16, pady=10)

            def _copy_code():
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(code)
                    messagebox.showinfo("邀请好友", "推广码已复制：%s" % code, parent=win)
                except Exception:          # noqa: BLE001
                    pass

            def _copy_text():
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(box.get("1.0", "end").strip())
                    messagebox.showinfo("邀请好友", "邀请文案已复制，直接发群即可", parent=win)
                except Exception:          # noqa: BLE001
                    pass

            tk.Button(btns, text="复制推广码", command=_copy_code,
                      bg="#4f8cff", fg="#fff", relief=tk.FLAT,
                      width=12).pack(side=tk.LEFT)
            tk.Button(btns, text="复制邀请文案", command=_copy_text,
                      bg="#2a3140", fg="#9cc7ff", relief=tk.FLAT,
                      width=12).pack(side=tk.LEFT, padx=(8, 0))
            tk.Button(btns, text="关闭", command=win.destroy,
                      bg="#2a3140", fg="#c3cad8", relief=tk.FLAT,
                      width=8).pack(side=tk.RIGHT)
            try:
                self._theme_dialog(win)
            except Exception:  # noqa: BLE001
                pass
        except Exception as _e:            # noqa: BLE001
            try:
                messagebox.showerror("邀请好友", "生成推广码失败：%r" % (str(_e)[:100],))
            except Exception:              # noqa: BLE001
                pass

    # ---------- 小红书入口 ----------
    def _load_promo(self):
        try:
            if PROMO is None:
                return

            def _worker():
                d = {}
                try:
                    d = PROMO.get()
                except Exception:          # noqa: BLE001
                    d = {}
                try:
                    self.root.after(0, lambda: self._apply_promo(d))
                except Exception:          # noqa: BLE001
                    pass

            import threading as _th
            _th.Thread(target=_worker, daemon=True).start()
        except Exception:                  # noqa: BLE001
            pass

    def _apply_promo(self, d):
        try:
            name = str((d or {}).get("xhs_name") or "").strip()
            url = str((d or {}).get("xhs_url") or "").strip()
            if not name:
                return
            self._xhs_name = name
            self._xhs_url = url
            self.xhs_label.config(text="📕 小红书：%s" % name)
            self.xhs_label.pack(side=tk.LEFT, padx=(18, 4))
            self.xhs_copy_btn.pack(side=tk.LEFT, padx=(0, 6))
            if url:
                self.xhs_open_btn.pack(side=tk.LEFT)
        except Exception:                  # noqa: BLE001
            pass

    def _copy_xhs(self):
        try:
            name = getattr(self, "_xhs_name", "")
            if not name:
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(name)
            messagebox.showinfo("小红书", "已复制账号名：%s\n\n打开小红书搜索即可关注。" % name)
        except Exception:                  # noqa: BLE001
            pass

    def _open_xhs(self):
        try:
            url = getattr(self, "_xhs_url", "")
            if url:
                os.startfile(url)
            else:
                messagebox.showinfo("小红书", "请在小红书搜索：%s" % self._xhs_name)
        except Exception:                  # noqa: BLE001
            try:
                messagebox.showinfo("小红书", "请在小红书搜索：%s" % getattr(self, "_xhs_name", ""))
            except Exception:              # noqa: BLE001
                pass

    def _init_invite(self):
        """推广码初始化：已绑定账号跳过；invite.txt / 首次弹窗 → 暂存到 pending。"""
        try:
            self._dbg("[invite] start")
            cfg = self._load_cfg()
            uid = 0
            try:
                uid = int(self.parse_uid() or 0)
            except Exception:              # noqa: BLE001
                uid = 0
            if uid and str(uid) in (cfg.get("invite_codes") or {}):
                self._dbg("[invite] uid=%s already bound" % uid)
                return
            code = str(cfg.get("invite_pending_code") or "").strip().upper()
            if not code:
                for base in (WORK, getattr(_CP, "DATA", ""),
                             os.path.dirname(os.path.abspath(sys.executable))
                             if getattr(sys, "frozen", False) else ""):
                    if not base:
                        continue
                    fp = os.path.join(base, "invite.txt")
                    if not os.path.isfile(fp):
                        continue
                    try:
                        with open(fp, encoding="utf-8") as fh:
                            code = fh.read().strip().split()[0][:16].upper()
                    except Exception:      # noqa: BLE001
                        code = ""
                    if not code:
                        continue
                    _st, _msg = ("offline", "") if IC is None else IC.verify(code)
                    if _st == "invalid":
                        self._append("[推广] invite.txt 推广码无效：%s" % code)
                        try:
                            messagebox.showwarning(
                                "推广码",
                                "客户端目录 invite.txt 中的推广码无效：\n%s\n\n已忽略。"
                                % _msg, parent=self.root)
                        except Exception:  # noqa: BLE001
                            pass
                        code = ""
                    else:
                        cfg["invite_pending_code"] = code
                        cfg["invite_asked"] = True
                        self._save_cfg(cfg)
                        self._append("[推广] 已读取推广码：%s（登录后绑定账号）"
                                     % code)
                        return
            if code or cfg.get("invite_asked"):
                return
            for _try in range(3):
                val = simpledialog.askstring(
                    "推广码（选填）",
                    "如果有推广人给你的推广码，请填在这里（可留空，不影响使用）：",
                    parent=self.root)
                _v = str(val or "").strip().upper()[:16]
                if not _v:
                    break
                _st, _msg = ("offline", "") if IC is None else IC.verify(_v)
                _own = IC.decode(_v) if IC is not None else None
                if _own and uid and int(_own) == uid:
                    try:
                        messagebox.showwarning(
                            "推广码", "不能填写自己账号的推广码，请重试。",
                            parent=self.root)
                    except Exception:      # noqa: BLE001
                        pass
                    continue
                if _st == "valid":
                    cfg["invite_pending_code"] = _v
                    self._append("[推广] 已记录推广码：%s（登录后绑定账号）" % _v)
                    break
                if _st == "offline":
                    cfg["invite_pending_code"] = _v
                    self._append("[推广] 已记录推广码：%s（暂时无法联网校验，登录后绑定）" % _v)
                    break
                try:
                    messagebox.showwarning("推广码", "%s\n\n请重试，或留空跳过。" % _msg,
                                           parent=self.root)
                except Exception:      # noqa: BLE001
                    pass
            cfg["invite_asked"] = True
            self._save_cfg(cfg)
        except Exception as _e:            # noqa: BLE001
            self._dbg("[invite] err: %r" % (str(_e)[:200],))

    def _autotest_flow(self):
        want = os.environ.get("FLASH_GUI_AUTOTEST")
        for name, uid in ACCOUNTS:
            if uid:
                self.acc_var.set(name)
                break
                break
        self.login_account()
        if want == "start":
            self.root.after(6000, self.start)

    def _demo_battle(self):
        for ln in (
            "[BAT] start opp=045AA27D",
            "[BAT] lineup my=124,70,12,18,32,34 opp=37,40,124,70,12,18",
            "[BAT] r=1 my=6AF01B46 hp=568/568 sk=96DF opp=68DF7519 hp=1485/1485 mySp=124 oppSp=37",
            "[BAT] r=2 my=6AF01B46 hp=420/568 sk=96DF opp=68DF7519 hp=1100/1485 mySp=124 oppSp=37",
            "[BAT] death 6AF01B46,6AF01B47",
            "[BAT] deathSp=124,70",
            "[BAT] switch -> 6AF01B48 sp=12",
            "[BAT] r=3 my=6AF01B48 hp=435/435 sk=9687 opp=68DF7519 hp=900/1485 mySp=12 oppSp=40",
            "[BAT] end rounds=3",
        ):
            self._append(ln)

    _FRIENDLY_RULES = (
        (r"^游戏服候选:.*$", "正在连接服务器…"),
        (r"^登录模式：.*$", None),
        (r"^游戏服登录成功.*$", None),
        (r"^登录成功（.*$", "登录成功，正在加载角色数据…"),
        (r"^\[世界\] 世界数据加载完成.*$", "角色数据加载完成"),
        (r"^\[初始化\].*$", None),
        (r"^\[阵容\].*$", None),
        (r"^\[阵容等级\].*$", None),
        (r"^登录成功[:：].*$", "登录成功"),
        (r"^自动重连成功.*$", "已自动重连"),
        (r"^模式：持续连打.*（3v3）$", "开始 3v3 自动连打"),
        (r"^模式：持续连打.*（6v6）$", "开始 6v6 自动连打"),
        (r"^模式：.*$", "开始自动连打"),
        (r"^\[巅峰\] 官方序列预开面板.*$", None),
        (r"^进巅峰成功.*$", "已进入巅峰，开始匹配…"),
        (r"^进巅峰被拒.*→ (.*)$", r"进不去巅峰：\1"),
        (r"^进巅峰无回执.*$", "进巅峰超时，稍后重试"),
        (r"^再次进巅峰 OK.*$", "重新进入巅峰，开始匹配…"),
        (r"^再次进巅峰失败$", "重新进入巅峰失败"),
        (r"^\[统计\] 进巅峰耗时.*$", None),
        (r"^\[频率限制\] 已记录本次进巅峰.*$", None),
        (r"^★?\s*匹配成功.*$", "匹配成功！正在备战…"),
        (r"^\[统计\] 匹配耗时.*$", None),
        (r"^对手宠物 \d+.*$", "已读取对手阵容"),
        (r"^45143 对手禁我方:.*$", "对手已禁用我方 2 只精灵"),
        (r"^对手风格:.*$", None),
        (r"^对手属性:.*$", None),
        (r"^预测对手禁我方:.*$", None),
        (r"^核心宠:.*$", None),
        (r"^首发\(策略\).*$", None),
        (r"^BP: 禁 .* 选 .*$", "BP 完成，等待开战…"),
        (r"^BP 脚本.*$", "BP 完成，等待开战…"),
        (r"^\s*BP stage\d+ 已发$", None),
        (r"^\s*BP 阶段\d+ 已发.*$", None),
        (r"^\s*策略:.*$", None),
        (r"^S2C \d+.*$", None),
        (r"^2441 .*$", None),
        (r"^\s*S2C 2394.*$", None),
        (r"^★?\\s*45139 回执.*$", "匹配成功，正在读取对手信息…"),
        (r"^\\s*✦ .*$", None),
        (r"^\\s*→ 出招 .*$", None),
        (r"^\\s*✓ BP 已采纳.*$", None),
        (r"^\\s*λ .*$", None),
        (r"^\\s*⚑ 战斗 \\d+ 秒无任何回包.*$", None),
        (r"^\\s*⚑ 对手/服务器长时间无响应.*$", "对手长时间无响应，等待本局结束（不认输）"),
        (r"^🏁 战斗结束.*$", None),
        (r"^本局结束 body=.*$", None),
        # v1.9.22: 防御性隐藏任何漏出的原始二进制/结果字典行（正常日志已不再输出）。
        (r"^.*body=[0-9A-Fa-f]{8,}.*$", None),
        (r"^.*result=\{'reason'.*$", None),
        (r"^socket closed while waiting.*$", "会话连接断开，正在自动重连…"),
        (r"^检测到会话已断开.*$", None),
        (r"^✗ 匹配被拒.*→ (.*)$", r"匹配被拒绝：\1"),
        (r"^匹配被服务器拒绝.*$", "服务器拒绝匹配（账号可能被临时限制），已停止"),
        (r"^连接已断开，会话结束.*$", "连接已断开，请重新登录"),
        (r"^检测到会话已断开 → 自动重连$", "连接断开，正在自动重连…"),
        (r"^对话进程已退出.*$", "会话进程已退出"),
        (r"^\\s*⚠ 服务端判定技能.*$", None),
        (r"^\\s*⚠ 技能 .*判定无效.*$", None),
        (r"^\\s*⚑ 选技为空.*$", None),
        (r"^\\s*\\[选技\\].*$", None),
        (r"^\\s*⚑ 技能 .*连续 0 伤害.*$", None),
        (r"^\\s*→ 出招 .*$", None),
        (r"^\\s*⚑ 本宠技能全部被判无效.*$", None),
        (r"^\s*λ .*$", None),
        (r"^\s*☠ 我方.*$", None),
        (r"^\s*⚑ 换宠多次被拒.*$", None),
        (r"^\s*⚑ 换宠目标不被服务器接受.*$", "服务器队伍不同步，已停止操作等待本局结束"),
        (r"^\s*⚠ 保活检测到连接断开.*$", "连接断开，正在重连…"),
        (r"^\s*保活检测.*$", None),
        (r"^第 \d+ 局结果：.*$", None),
        (r"^\s*⚑ 长时间无有效动作.*$", "长时间无有效动作，等待本局结束（不认输）"),
        (r"^\[战斗\] start.*$", "战斗开始！"),
        (r"^\[战斗\] lineup.*$", "双方阵容已确认"),
        (r"^\[战斗\] r=.*$", None),
        (r"^\[战斗\] deathSp=.*$", None),
        (r"^\[战斗\] death .*$", None),
        (r"^\[战斗\] switch ->.*$", None),
        (r"^\[战斗\] end rounds=(\d+)$", r"本局结束，共 \1 回合"),
        (r"^\s*2505 回合结算.*$", None),
        (r"^⚔ S2C 2504.*$", None),
        (r"^.*技能 .* 未生效.*$", None),
        (r"^.*换宠.*空回执.*$", None),
        (r"^.*换宠未确认.*$", None),
        (r"^\s+λ .*$", None),
        (r"^\s+⚑ 低血量主动换宠.*$", "血量过低，主动换宠"),
        (r"^\s+⇄ .*$", "对位劣势，主动换宠"),
        (r"^\s+📜 .*$", None),
        (r"^\s+✦ .*$", None),
        (r"^\s+→ 出招.*$", None),
        (r"^\s+☠ 我方.*阵亡.*$", None),
        (r"^\s+⚠ 服务器阵容与 BP 不一致.*$", "服务器未采用 BP 阵容，已自动按实际阵容继续"),
        (r"^\s+⚠ BP 未被采纳.*$", None),
        (r"^\s+✓ BP 已采纳.*$", None),
        (r"^\s+⚠ 技能 .*0 伤害.*$", None),
        (r"^\s+⚑ 换宠多次被拒.*$", "多次换宠被拒，等待本局结束"),
        (r"^第 \d+ 局结果：完成战斗$", None),
        (r"^\[统计\] 战斗耗时.*$", None),
        (r"^\[(?:STAT|统计)\] 本局记录 .*回合=(\S+) 结果=(\S+)$",
         r"本局结束：回合 \1，结果 \2"),
        (r"^\[节奏\] 下一局前等待 ([\d.]+) 秒$", r"稍等 \1 秒后进行下一局"),
        (r"^第 \d+ 局未开战.*$", "本局未开战（对手取消/连接中断），已自动重连"),
        (r"^本局异常结束.*$", "本局异常结束，正在自动重连…"),
        (r"^第 \d+ 局匹配失败$", "未匹配到对手"),
        (r"^连续模式：未匹配到对手.*$", "继续等待匹配…"),
        (r"^连续模式：匹配失败后自动重连.*$", "正在自动重连后重试…"),
        (r"^已请求停止.*$", "已请求停止，当前局结束后停止"),
        (r"^退出登录.*$", "已退出登录"),
        (r"^战斗中断线.*$", "战斗连接中断，正在重连…"),
        (r"^开战前断线.*$", "对手取消/连接中断，本局不计胜负"),
        (r"^安全认输.*$", "长时间无有效动作，已安全结束本局"),
        (r"^无可用换宠目标.*$", None),
    )

    def _friendly_log(self, line):
        """把技术日志转换为普通用户可读提示；None 表示界面不显示。"""
        import re as _re
        s = str(line)
        m = _re.match(r"^\[\d\d:\d\d:\d\d\]\s*\[U\d+\]\s*(.*)$", s)
        msg = m.group(1) if m else s
        if msg.startswith("[BAT]"):
            msg = "[战斗]" + msg[5:]

        def _sp_name(sp):
            try:
                sp = int(sp)
            except Exception:                  # noqa: BLE001
                return str(sp) or "未知精灵"
            return self._pet_name(sp) if sp else "未知精灵"

        def _ct_name(ct_hex, sp_fallback=0):
            if sp_fallback:
                return _sp_name(sp_fallback)
            return str(ct_hex or "") or "未知精灵"

        m = _re.match(r"^\[战斗\] start\b", msg)
        if m:
            return "⚔ 战斗开始！"
        m = _re.match(r"^\[战斗\] lineup my=(.*?) opp=(.*)$", msg)
        if m:
            _my = [_sp_name(x) for x in _re.split(r"[,、]", m.group(1)) if x]
            _op = [_sp_name(x) for x in _re.split(r"[,、]", m.group(2)) if x]
            return "我方阵容：%s\n对手阵容：%s" % ("、".join(_my), "、".join(_op))
        m = _re.match(
            r"^\[战斗\] r=(\d+) my=(\S+) hp=([0-9/-]+) sk=(\S+) "
            r"opp=(\S+) hp=([0-9/-]+)(?: mySp=(\d+) oppSp=(\d+))?", msg)
        if m:
            _turn = m.group(1)
            _my_sp = int(m.group(7)) if m.group(7) else 0
            _op_sp = int(m.group(8)) if m.group(8) else 0
            _my = _ct_name(m.group(2), _my_sp)
            _op = _ct_name(m.group(5), _op_sp)
            _sk_raw = m.group(4)
            if _sk_raw in ("0000", "未出招", "无技能", "-"):
                _sk_txt = "（未出招）"
            elif _re.fullmatch(r"[0-9A-Fa-f]{4}", _sk_raw):
                _sk_txt = "使用 " + self._move_name(_sk_raw)
            else:
                _sk_txt = "使用 " + _sk_raw
            _my_hp = m.group(3)
            _op_hp = m.group(6)
            _note = ""
            if _my_hp == "0/0":
                _my_hp = "--（未下发）"
            if _op_hp == "0/0":
                _op_hp = "--（未下发）"
                _note = " ⚠ 对手血量未下发"
            return "第%s回合：%s HP %s %s ｜ 对手 %s HP %s%s" % (
                _turn, _my, _my_hp, _sk_txt, _op, _op_hp, _note)
        m = _re.match(r"^\[战斗\] deathSp=(.+)$", msg)
        if m:
            _names = [_sp_name(x) for x in _re.split(r"[,、]", m.group(1)) if x]
            if _names:
                return "阵亡：%s" % "、".join(_names)
            return None
        m = _re.match(r"^\[战斗\] switch -> (\S+?)(?: sp=(\d+))?$", msg)
        if m:
            _sp = int(m.group(2)) if m.group(2) else 0
            return "换宠：%s" % _ct_name(m.group(1), _sp)
        m = _re.match(r"^\[战斗\] end rounds=(\d+)$", msg)
        if m:
            _rd = int(m.group(1))
            _tip = ""
            if _rd <= 3:
                _tip = "（结束较快：对手可能认输/掉线/阵容不全，服务器正常结算）"
            return "══ 本局结束（%s 回合）══%s" % (m.group(1), _tip)

        for pat, rep in self._FRIENDLY_RULES:
            try:
                if _re.match(pat, msg):
                    if rep is None:
                        return None
                    return _re.sub(pat, rep, msg)
            except Exception:                  # noqa: BLE001
                continue
        return msg

    def _ui_log(self, line):
        try:
            _ld = os.path.join(WORK, "logs")
            os.makedirs(_ld, exist_ok=True)
            with open(os.path.join(_ld, "gui_%s.log"
                                   % time.strftime("%Y-%m-%d")),
                      "a", encoding="utf-8") as fh:
                fh.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), line))
        except OSError:
            pass

    def _clear_log(self):
        try:
            self.log.delete("1.0", tk.END)
            self.log_count.config(text="0 行")
        except Exception:                  # noqa: BLE001
            pass

    def _copy_log(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.log.get("1.0", "end-1c"))
            messagebox.showinfo("运行日志", "已复制当前日志")
        except Exception:                  # noqa: BLE001
            pass

    def _append(self, line):
        self._ui_log(line)
        try:
            _disp = self._friendly_log(line)
        except Exception:                      # noqa: BLE001
            _disp = line
        if _disp:
            _tag = ""
            if any(_k in line for _k in ("失败", "错误", "异常", "断开", "闪退",
                                          "拒绝", "崩溃")):
                _tag = "err"
            elif any(_k in line for _k in ("警告", "超时", "未生效", "疑似",
                                            "限制", "重试")):
                _tag = "warn"
            elif any(_k in line for _k in ("成功", "胜利", "结果 胜", "已保存",
                                            "已就绪", "已下载")):
                _tag = "ok"
            elif "♥" in line or "[HEAL]" in line:
                _tag = "heal"
            elif "[统计]" in line or "[STAT]" in line:
                _tag = "stat"
            elif "⚑" in line or "[推广]" in line:
                _tag = "info"
            try:
                self.log.insert(tk.END, _disp + "\n", (_tag,) if _tag else ())
                if getattr(self, "log_auto", None) is None or self.log_auto.get():
                    self.log.see(tk.END)
                _lc = int(self.log.index("end-1c").split(".")[0])
                self.log_count.config(text="%d 行" % max(0, _lc - 1))
            except Exception:          # noqa: BLE001
                pass
        # 解析统计行
        import re as _re
        m = _re.search(r"\[(?:STAT|统计)\] 进巅峰耗时 ([\d.]+)s", line)
        if m:
            self.update_cur(enter=float(m.group(1)))
        m = _re.search(r"\[(?:STAT|统计)\] 匹配耗时 ([\d.]+)s", line)
        if m:
            self.update_cur(match=float(m.group(1)))
        m = _re.search(r"\[(?:STAT|统计)\] 战斗耗时 [\d.]+s 回合 (\d+) 结果 (\S+)", line)
        if m:
            self.update_cur(rounds=int(m.group(1)), result=m.group(2))
        m = _re.search(r"\[(?:BAT|战斗)\] start opp=(\S+)", line)
        if m:
            for item in self.battle.get_children():
                self.battle.delete(item)
            self.battle_label.config(text="本局战斗：开始，对手 %s" % m.group(1), fg="#9cf")
            for _w in (self.my_av, self.opp_av):
                _w.config(image="", text="?", fg="#666", width=4, height=2)
            self.my_name.config(text="我方：--")
            self.opp_name.config(text="对手：--")
            self.my_hp.config(text="HP --")
            self.opp_hp.config(text="HP --")
            for _bar in (self.my_hpbar, self.opp_hpbar):
                try:
                    _bar.delete("all")
                except Exception:  # noqa: BLE001
                    pass
            self.lineup_my_txt.config(text="")
            self.lineup_opp_txt.config(text="")
        m = _re.search(r"\[(?:BAT|战斗)\] lineup my=(.*?) opp=(.*)$", line)
        if m:
            self._build_lineup("my", [x for x in _re.split(r"[,、]", m.group(1)) if x])
            self._build_lineup("opp", [x for x in _re.split(r"[,、]", m.group(2)) if x])
        m = _re.search(r"\[(?:BAT|战斗)\] r=(\d+) my=(\S+) hp=(\S+) sk=(\S+) "
                       r"opp=(\S+) hp=(\S+)(?: mySp=(\d+) oppSp=(\d+))?", line)
        if m and m.group(2) != "-":
            _my_raw, _op_raw = m.group(2), m.group(5)
            _my_sp = int(m.group(7)) if m.group(7) else self._species_from_name(_my_raw)
            _op_sp = int(m.group(8)) if m.group(8) else self._species_from_name(_op_raw)
            _my_nm = self._pet_name(_my_sp) if _my_sp else _my_raw
            _op_nm = self._pet_name(_op_sp) if _op_sp else _op_raw
            _my_hp = m.group(3)
            _op_hp = m.group(6)
            _unk = ("0/0", "None/None", "--/--", "-")
            _my_hp_show = _my_hp if _my_hp not in _unk else "--"
            _op_hp_show = _op_hp if _op_hp not in _unk else "--"
            _sk_raw = m.group(4)
            if _sk_raw in ("0000", "未出招", "无技能", "-"):
                _sk_nm = "未出招"
            elif _re.fullmatch(r"[0-9A-Fa-f]{4}", _sk_raw):
                _sk_nm = self._move_name(_sk_raw)
            else:
                _sk_nm = _sk_raw
            self.battle.insert("", "end", values=(
                m.group(1), _my_nm, _my_hp_show, _sk_nm,
                _op_nm, _op_hp_show))
            kids = self.battle.get_children()
            if len(kids) > 8:
                self.battle.delete(kids[0])
            self._set_big_pet("my", _my_raw, ("" if _my_hp_show == "--" else _my_hp))
            self._set_big_pet("opp", _op_raw, ("" if _op_hp_show == "--" else _op_hp))
            if _my_hp_show != "--":
                self._set_hp_bar(self.my_hpbar, _my_hp)
            else:
                self.my_hp.config(text="HP --（未下发）")
                try:
                    self.my_hpbar.delete("all")
                except Exception:      # noqa: BLE001
                    pass
            if _op_hp_show != "--":
                self._set_hp_bar(self.opp_hpbar, _op_hp)
            else:
                self.opp_hp.config(text="HP --（未下发）")
                try:
                    self.opp_hpbar.delete("all")
                except Exception:      # noqa: BLE001
                    pass
            _lbl = ("本局战斗：回合 %s ｜ 我方 %s HP %s ｜ 对手 %s HP %s")
            _lbl = _lbl % (m.group(1), _my_nm, _my_hp_show, _op_nm, _op_hp_show)
            if _op_hp_show == "--":
                _lbl += "（对手血量未下发）"
            self.battle_label.config(text=_lbl, fg="#9cf")
        m = _re.search(r"\[(?:BAT|战斗)\] deathSp=(\S+)", line)
        if m and m.group(1):
            _names = []
            for _x in _re.split(r"[,、]", m.group(1)):
                _sp = self._species_from_name(_x)
                _names.append(self._pet_name(_sp) if _sp else _x)
            self.battle_label.config(
                text=self.battle_label.cget("text") + " ｜ 阵亡 " + "、".join(_names),
                fg="#f88")
        m = _re.search(r"\[(?:BAT|战斗)\] switch -> (\S+?)(?: sp=(\d+))?$", line)
        if m:
            _raw = m.group(1)
            _sp = int(m.group(2)) if m.group(2) else self._species_from_name(_raw)
            _txt = self._pet_name(_sp) if _sp else _raw
            self._set_big_pet("my", _raw, "")
            self.battle_label.config(
                text=self.battle_label.cget("text") + " ｜ 换宠→" + _txt, fg="#ff8")
        m = _re.search(r"\[(?:BAT|战斗)\] end rounds=(\d+)", line)
        if m:
            self.battle_label.config(text="本局结束：共 %s 回合" % m.group(1), fg="#8f8")
        if ("[ROSTER]" in line) or ("[阵容]" in line):
            self._on_roster_line(line)
        if ("[HEAL]" in line) or ("[治疗]" in line):
            self.status.config(text=line.strip(), fg="#8cf")
        if ("[STAT] 本局记录" in line) or ("[统计] 本局记录" in line) or ("本局记录" in line):
            self._cur = {}
            self.refresh_cumulative()
        if "解禁探测" in line or "45137 空回执" in line:
            self.status.config(text=line.strip(), fg="#f88")
        elif ("快会话" in line) or ("login OK" in line) or ("登录成功" in line):
            self.status.config(text=line.strip(), fg="#8f8")
        elif "匹配成功" in line:
            self.status.config(text=line.strip(), fg="#8cf")
        elif "开战" in line or "战斗结束" in line or "结果:" in line:
            self.status.config(text=line.strip(), fg="#ff8")
        elif "频率限制" in line:
            self.status.config(text=line.strip(), fg="#f80")

    def _done(self, rc):
        self.proc = None
        requested = self.stop_file is not None and self.stop_file.exists()
        if self.stop_file is not None:
            self.stop_file.unlink(missing_ok=True)
        self.force_btn.config(state=tk.DISABLED)
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.status.config(text="已结束（exit=%d）" % rc, fg="#aaa")
        self.refresh_cumulative()
        if requested and rc == 0:
            self.status.config(text="已停止")
        if self.close_pending:
            self.root.destroy()

    def stop_legacy(self):
        if self.proc is not None:
            try:
                self.stop_file.touch()
            except OSError as exc:
                messagebox.showerror("停止请求失败", str(exc))
                return
            self.stop_btn.config(state=tk.DISABLED)
            self.force_btn.config(state=tk.NORMAL)
            self.status.config(text="已请求停止，等待运行进程退出", fg="#f80")

    def force_stop_legacy(self):
        if self.proc and messagebox.askyesno("强制退出", "立即中断运行进程？当前局可能无法结算。"):
            self.proc.terminate()

    def on_close_legacy(self):
        if self.proc:
            self.close_pending = True
            self.stop()
        else:
            self.root.destroy()


def main():
    _UIT.enable_dpi()
    root = tk.Tk()
    try:
        style = ttk.Style()
        style.theme_use("clam")
    except Exception:
        pass
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
