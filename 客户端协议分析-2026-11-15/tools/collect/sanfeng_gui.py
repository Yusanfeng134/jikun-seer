"""sanfeng巅峰助手 v2 —— 布局参考重聚（菜单栏 + 登录/巅峰/对战/资讯 标签页）。"""

from __future__ import annotations
import paths  # noqa: E402

import glob
import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import CFG, load_cfg, refresh_token, save_cfg   # noqa: E402

BODY_DIR = r"C:\pktcap\mitm\bodies"
MITM_SCRIPT = os.path.join(_HERE, "mitm_proxy.ps1")
LAUNCHER = r"D:\SeerLauncher\SeerLauncher.exe"
LOG_FILE = paths.runtime_file("sanfeng.log")
PET_IMG = paths.PET_IMG
PEAK_ROOT = paths.PEAK_ROOT

BG = "#0f1720"
BG2 = "#16222e"
BG3 = "#1d2c3a"
FG = "#cfdcea"
FG2 = "#7b93ab"
ACC = "#3f8cff"
WIN = "#4fd47a"
LOSE = "#ff7d7d"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("sanfeng巅峰助手 v2.1")
        root.geometry("1100x760")
        root.configure(bg=BG)
        self.runner = None
        self.multi = None
        self._dash = None
        self.mitm_proc = None
        self._adding_account = False
        self._active_slot = ""
        self._imgs = {}
        self.mode = tk.IntVar(value=2)
        self.auto_reconnect = tk.BooleanVar(value=True)
        self.show_item = tk.BooleanVar(value=False)
        self.interval = tk.IntVar(value=150)
        self._check_license()
        self._build_style()
        self._build_menu()
        self._build_tabs()
        self._tick()
        self.root.after(3000, self._auto_update_check)
        # 系统托盘
        try:
            import tray as tray_mod
            self.tray = tray_mod.Tray(self)
            self.tray.start()
            self.log_both("系统托盘已启用（关闭窗口将最小化到托盘）")
        except Exception as e:                       # noqa: BLE001
            self.tray = None
            self.log_both("托盘初始化失败: %s" % e)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        if self._need_onboarding():
            self.root.after(1200, self.start_onboarding)
        # 快捷键
        try:
            self.root.bind("<F5>", lambda e: self.on_start(1))
            self.root.bind("<F6>", lambda e: self.on_start(2))
            self.root.bind("<F7>", lambda e: self.on_stop())
            self.root.bind("<F8>", lambda e: self.on_dashboard())
        except Exception:                            # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 授权
    def _mark_onboarded(self):
        try:
            from seer_client import load_cfg, save_cfg
            cfg = dict(load_cfg() or {})
            cfg["onboarded"] = 1
            save_cfg(cfg)
        except Exception:                            # noqa: BLE001
            pass

    def _need_onboarding(self):
        try:
            from seer_client import load_cfg
            cfg = load_cfg() or {}
            if cfg.get("onboarded"):
                return False
            import licensing
            # 已激活且有凭据视为老用户，不再打扰
            if licensing.status()[0] and (cfg.get("refresh_token") or cfg.get("token")):
                return False
            return True
        except Exception:                            # noqa: BLE001
            return False

    def start_onboarding(self):
        try:
            import onboarding
            onboarding.Wizard(self)
        except Exception as e:                       # noqa: BLE001
            self.log_both("引导向导启动失败: %s" % e)

    def _check_license(self):
        """启动时校验激活码；未激活则要求输入（可跳过试用）。"""
        # 新用户交由引导向导处理，避免重复弹窗
        try:
            if self._need_onboarding():
                self._license_msg = "待激活（引导向导）"
                return
        except Exception:                            # noqa: BLE001
            pass
        import tkinter.simpledialog as sd
        import licensing
        st_ok, msg, _info = licensing.status()
        if st_ok:
            self._license_msg = msg
            return
        for attempt in range(3):
            code = sd.askstring(
                "激活 sanfeng巅峰助手",
                "%s\n本机机器码：%s\n\n请输入激活码（留空进入试用）："
                % (msg, licensing.machine_id()),
                parent=self.root)
            if not code:
                self._license_msg = "试用模式"
                return
            ok, info = licensing.verify_key(code)
            if ok:
                licensing.save_license(code)
                self._license_msg = "已激活，到期 %s" % info["expire"]
                return
            import tkinter.messagebox as mb
            mb.showerror("激活失败", str(info))

    # ---------------------------------------------------------------- 样式
    def _build_style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=BG, foreground=FG, fieldbackground=BG3,
                     bordercolor=BG3, lightcolor=BG3, darkcolor=BG3)
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=BG2)
        st.configure("TLabel", background=BG, foreground=FG)
        st.configure("Dim.TLabel", background=BG, foreground=FG2)
        st.configure("TButton", background=BG3, foreground=FG, padding=(8, 4))
        st.map("TButton", background=[("active", "#27404f")])
        st.configure("Accent.TButton", background=ACC, foreground="#04121f")
        st.map("Accent.TButton", background=[("active", "#63b3ff")])
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=BG2, foreground=FG2, padding=(18, 6))
        st.map("TNotebook.Tab", background=[("selected", BG3)],
               foreground=[("selected", ACC)])
        st.configure("TCheckbutton", background=BG, foreground=FG)
        st.configure("TRadiobutton", background=BG, foreground=FG)

    # ---------------------------------------------------------------- 菜单栏
    def _build_menu(self):
        bar = tk.Menu(self.root)
        m1 = tk.Menu(bar, tearoff=0)
        m1.add_command(label="打开脚本目录", command=self.open_peak_dir)
        m1.add_command(label="重载规则", command=self.on_reload)
        m1.add_separator()
        m1.add_command(label="退出", command=self.root.quit)
        bar.add_cascade(label="菜单", menu=m1)

        m2 = tk.Menu(bar, tearoff=0)
        m2.add_command(label="方案商店", command=lambda: self.nb.select(2))
        m2.add_command(label="导入脚本包…", command=self.import_package)
        bar.add_cascade(label="插件中心", menu=m2)

        m3 = tk.Menu(bar, tearoff=0)
        m3.add_command(label="管理后台", command=self.on_dashboard)
        m3.add_command(label="打开日志文件", command=self.open_log)
        bar.add_cascade(label="数据", menu=m3)

        m4 = tk.Menu(bar, tearoff=0)
        m4.add_command(label="关于 sanfeng", command=self.about)
        bar.add_cascade(label="帮助", menu=m4)
        self.root.config(menu=bar)

    # ---------------------------------------------------------------- 标签页
    def _build_tabs(self):
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.tab_login = ttk.Frame(self.nb)
        self.tab_peak = ttk.Frame(self.nb)
        self.tab_battle = ttk.Frame(self.nb)
        self.tab_multi = ttk.Frame(self.nb)
        self.tab_info = ttk.Frame(self.nb)
        self.nb.add(self.tab_login, text="登录")
        self.nb.add(self.tab_peak, text="巅峰")
        self.nb.add(self.tab_battle, text="对战")
        self.nb.add(self.tab_multi, text="多开")
        self.nb.add(self.tab_info, text="资讯")
        self._build_login()
        self._build_peak()
        self._build_battle()
        self._build_multi_tab()
        self._build_info()

    # ---------------- 登录页
    def _build_login(self):
        p = self.tab_login
        left = ttk.Frame(p)
        left.pack(side="left", fill="y", padx=14, pady=12)

        row = ttk.Frame(left)
        row.pack(anchor="w", pady=4)
        ttk.Label(row, text="米米号：").pack(side="left")
        self.ent_uid = ttk.Entry(row, width=20)
        self.ent_uid.pack(side="left", padx=4)
        ttk.Button(row, text="管理", command=self.on_add_account).pack(side="left")
        try:
            cfg = load_cfg()
            if cfg.get("uid"):
                self.ent_uid.insert(0, cfg["uid"])
        except Exception:                            # noqa: BLE001
            pass

        row = ttk.Frame(left)
        row.pack(anchor="w", pady=4)
        ttk.Label(row, text="账号：").pack(side="left")
        self.cmb_acc = ttk.Combobox(row, width=26, state="readonly")
        self.cmb_acc.pack(side="left", padx=4)
        try:
            _accs = [n for n, _u in self._account_files()]
            self.cmb_acc["values"] = _accs or ["(无其他账号)"]
            if _accs:
                self.cmb_acc.set(_accs[0])
        except Exception:                            # noqa: BLE001
            pass
        ttk.Button(row, text="切换", command=self._switch_account).pack(side="left")

        # ---- 添加账号（独立输入区：账号密码由用户在登录器里输，此处负责开关抓取）
        acc_box = ttk.LabelFrame(left, text="添加账号（第 2 个号及以后）", padding=8)
        acc_box.pack(anchor="w", fill="x", pady=(8, 4))
        ttk.Label(acc_box,
                  text="点上「开始添加账号」→ 弹出登录器 → 用【另一个米米号】登录一次"
                       "（停在登录器首页，不要点开始游戏）→ 自动保存。",
                  style="Dim.TLabel", wraplength=560, justify="left").pack(anchor="w")
        arow = ttk.Frame(acc_box)
        arow.pack(anchor="w", pady=(6, 0))
        self.btn_add_acc = ttk.Button(arow, text="开始添加账号",
                                      style="Accent.TButton",
                                      command=self.on_add_account, width=16)
        self.btn_add_acc.pack(side="left", padx=(0, 8))
        self.lbl_add_state = ttk.Label(arow, text="", style="Dim.TLabel")
        self.lbl_add_state.pack(side="left")
        self.lst_accounts = tk.Listbox(acc_box, height=3, bg=BG2, fg=FG,
                                       relief="flat", font=("Consolas", 9),
                                       selectbackground=ACC, selectforeground="#04121f")
        self.lst_accounts.pack(fill="x", pady=(6, 0))
        self._refresh_account_list()

        row = ttk.Frame(left)
        row.pack(anchor="w", pady=4)
        self.var_debug = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="显示调试日志（S2C/协议帧）",
                        variable=self.var_debug).pack(side="left")

        ttk.Label(row, text="凭据：").pack(side="left")
        self.lbl_cred = ttk.Label(row, text="未登录", style="Dim.TLabel")
        self.lbl_cred.pack(side="left")
        self._refresh_cred()

        opts = ttk.Frame(left)
        opts.pack(anchor="w", pady=(10, 4))
        ttk.Checkbutton(opts, text="掉线自动重连", variable=self.auto_reconnect).grid(
            row=0, column=0, sticky="w", padx=(0, 14))
        ttk.Checkbutton(opts, text="显示道具获得", variable=self.show_item).grid(
            row=0, column=1, sticky="w")

        row = ttk.Frame(left)
        row.pack(anchor="w", pady=4)
        ttk.Label(row, text="出招间隔(ms)：").pack(side="left")
        ttk.Spinbox(row, from_=50, to=2000, increment=10, textvariable=self.interval,
                    width=8).pack(side="left", padx=4)

        row = ttk.Frame(left)
        row.pack(anchor="w", pady=8)
        ttk.Label(row, text="模式：").pack(side="left")
        ttk.Radiobutton(row, text="6v6", variable=self.mode, value=2).pack(side="left", padx=4)
        ttk.Radiobutton(row, text="3v3", variable=self.mode, value=1).pack(side="left", padx=4)

        btns = ttk.Frame(left)
        btns.pack(anchor="w", pady=12)
        self.btn_login = ttk.Button(btns, text="登录", style="Accent.TButton",
                                    command=self.on_login, width=16)
        self.btn_login.pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="验证凭据", command=self.on_verify).pack(side="left")

        self.log_login = scrolledtext.ScrolledText(left, width=66, height=12, bg=BG2, fg=FG,
                                                   relief="flat", font=("Consolas", 9))
        for _tag, _color in (("ok", "#4fd47a"), ("err", "#ff7d7d"),
                             ("warn", "#d0b45a"), ("info", FG)):
            try:
                self.log_login.tag_configure(_tag, foreground=_color)
            except Exception:                        # noqa: BLE001
                pass
        self.log_login.pack(fill="both", expand=True, pady=(10, 0))
        ttk.Label(left, text="当前版本：v2.1.0.0（自建协议客户端）",
                  style="Dim.TLabel").pack(anchor="w", pady=(6, 0))

    # ---------------- 巅峰页
    def _build_peak(self):
        p = self.tab_peak
        left = ttk.Frame(p)
        left.pack(side="left", fill="both", expand=True, padx=14, pady=12)

        ttk.Label(left, text="脚本方案（点击选中后设为对应模式）").pack(anchor="w")
        self.lst_pkg = tk.Listbox(left, bg=BG2, fg=FG, relief="flat", height=16,
                                  selectbackground=ACC, selectforeground="#04121f",
                                  font=("Microsoft YaHei", 9))
        self.lst_pkg.pack(fill="both", expand=True, pady=6)
        self._load_packages()

        row = ttk.Frame(left)
        row.pack(fill="x", pady=4)
        ttk.Button(row, text="设为 6V6 方案", command=lambda: self.set_pkg_mode(2)).pack(
            side="left", padx=(0, 6))
        ttk.Button(row, text="设为 3V3 方案", command=lambda: self.set_pkg_mode(1)).pack(
            side="left", padx=(0, 6))
        ttk.Button(row, text="导入脚本包…", command=self.import_package).pack(side="left")

        row = ttk.Frame(left)
        row.pack(fill="x", pady=4)
        ttk.Button(row, text="6V6 换精灵", command=lambda: self.show_lineup(2)).pack(
            side="left", padx=(0, 6))
        ttk.Button(row, text="3V3 换精灵", command=lambda: self.show_lineup(1)).pack(
            side="left", padx=(0, 6))
        ttk.Button(row, text="一键换精灵（执行）", style="Accent.TButton",
                   command=self.on_apply_lineup).pack(side="left")

        self.lbl_pkg = ttk.Label(left, text="当前 6V6 方案：—    当前 3V3 方案：—",
                                 style="Dim.TLabel")
        self.lbl_pkg.pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(p)
        right.pack(side="left", fill="y", padx=14, pady=12)
        ttk.Label(right, text="快捷入口", style="Dim.TLabel").pack(anchor="w")
        ttk.Button(right, text="背包阵容", width=16,
                   command=self.open_bag_window).pack(pady=3)
        ttk.Button(right, text="阵容预设", width=16,
                   command=lambda: self.show_lineup()).pack(pady=3)
        ttk.Button(right, text="背包助手", width=16,
                   command=lambda: self.log_both("背包助手：暂未实现")).pack(pady=3)
        ttk.Button(right, text="套装切换", width=16,
                   command=lambda: self.log_both("套装切换：暂未实现")).pack(pady=3)
        ttk.Button(right, text="方案商店", width=16,
                   command=lambda: self.nb.select(2)).pack(pady=(14, 3))
        ttk.Button(right, text="打开脚本目录", width=16,
                   command=self.open_peak_dir).pack(pady=3)

    # ---------------- 对战页
    def _build_battle(self):
        p = self.tab_battle
        cards = tk.Frame(p, bg=BG)
        cards.pack(fill="x", padx=14, pady=(12, 8))
        self.card = {}
        for i, (k, label) in enumerate((("total", "总局数"), ("rate", "胜率"),
                                        ("wd", "胜 / 负"), ("state", "状态"))):
            c = tk.Frame(cards, bg=BG2, padx=16, pady=10)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            cards.columnconfigure(i, weight=1)
            tk.Label(c, text=label, bg=BG2, fg=FG2, font=("Microsoft YaHei", 9)).pack(anchor="w")
            v = tk.Label(c, text="—", bg=BG2, fg="#ffffff",
                         font=("Microsoft YaHei", 18, "bold"))
            v.pack(anchor="w")
            self.card[k] = v

        bp = tk.Frame(p, bg=BG2, padx=12, pady=8)
        bp.pack(fill="x", padx=14, pady=(0, 8))
        self.round_lbl = tk.Label(bp, text="等待对战…", bg=BG2, fg=ACC,
                                  font=("Microsoft YaHei", 10))
        self.round_lbl.pack()
        # 实时对局面板（剩余精灵 / 回合 / 伤害）
        self.pos_lbl = tk.Label(bp, text="", bg=BG2, fg=FG2,
                                font=("Microsoft YaHei", 9))
        self.pos_lbl.pack()
        # 伤害飘字画布
        self.fx = tk.Canvas(bp, height=26, bg=BG2, highlightthickness=0)
        self.fx.pack(fill="x", padx=40)
        row = tk.Frame(bp, bg=BG2)
        row.pack(pady=4)
        self.img_my = tk.Label(row, bg=BG2)
        self.img_my.grid(row=0, column=0)
        self.lbl_my = tk.Label(row, text="我方", bg=BG2, fg=FG,
                               font=("Microsoft YaHei", 9), justify="center")
        self.lbl_my.grid(row=1, column=0, pady=(4, 0))
        tk.Label(row, text="VS", bg=BG2, fg="#ff9f43",
                 font=("Microsoft YaHei", 12, "bold")).grid(row=0, column=1, rowspan=2, padx=24)
        self.img_opp = tk.Label(row, bg=BG2)
        self.img_opp.grid(row=0, column=2)
        self.lbl_opp = tk.Label(row, text="对手", bg=BG2, fg=FG,
                                font=("Microsoft YaHei", 9), justify="center")
        self.lbl_opp.grid(row=1, column=2, pady=(4, 0))

        ops = tk.Frame(p, bg=BG)
        ops.pack(fill="x", padx=14, pady=(0, 8))
        self.btn_3v3 = ttk.Button(ops, text="开始 3v3", style="Accent.TButton",
                                  command=lambda: self.on_start(1), state="disabled")
        self.btn_3v3.pack(side="left", padx=(0, 6))
        self.btn_6v6 = ttk.Button(ops, text="开始 6v6", style="Accent.TButton",
                                  command=lambda: self.on_start(2), state="disabled")
        self.btn_6v6.pack(side="left", padx=(0, 6))
        self.btn_reload = ttk.Button(ops, text="重载规则", command=self.on_reload)
        self.btn_reload.pack(side="left", padx=(0, 6))
        self.btn_stop = ttk.Button(ops, text="停止（打完本局）", command=self.on_stop,
                                   state="disabled")
        self.btn_stop.pack(side="left")

        self.txt_battle = scrolledtext.ScrolledText(p, bg=BG2, fg=FG, relief="flat",
                                                    font=("Consolas", 9))
        for _tag, _color in (("ok", "#4fd47a"), ("err", "#ff7d7d"),
                             ("warn", "#d0b45a"), ("info", FG)):
            try:
                self.txt_battle.tag_configure(_tag, foreground=_color)
            except Exception:                        # noqa: BLE001
                pass
        self.txt_battle.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    # ---------------- 多开页
    def _build_multi_tab(self):
        p = self.tab_multi
        bar = tk.Frame(p, bg=BG)
        bar.pack(fill="x", padx=14, pady=(12, 6))
        ttk.Button(bar, text="全部启动", style="Accent.TButton",
                   command=self.multi_start_all).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="全部停止",
                   command=self.multi_stop_all).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="刷新", command=self.multi_refresh).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="抓新号", command=self.on_add_account).pack(side="left")
        self.multi_msg = tk.Label(bar, text="", bg=BG, fg=FG2,
                                  font=("Microsoft YaHei", 9))
        self.multi_msg.pack(side="left", padx=10)

        cols = ("账号", "状态", "模式", "今日局数", "胜/负", "胜率")
        self.tv_multi = ttk.Treeview(p, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (130, 150, 70, 90, 90, 80)):
            self.tv_multi.heading(c, text=c)
            self.tv_multi.column(c, width=w, anchor="w")
        self.tv_multi.pack(fill="both", expand=True, padx=14, pady=6)
        tk.Label(p, text="提示：多开使用独立凭据（capture\\seer_auth*.enc），"
                         "各号独立排队、独立战绩。",
                 bg=BG, fg=FG2, font=("Microsoft YaHei", 8)).pack(anchor="w", padx=16)

    def _cleanup_live(self):
        """清理超过 30 秒的心跳文件（残留状态）。"""
        try:
            import glob
            import json as _json
            for f in glob.glob(os.path.join(paths.PKTCAP, "telemetry", "live_*.json")):
                try:
                    d = _json.load(open(f, encoding="utf-8"))
                    if time.time() - float(d.get("ts") or 0) > 30:
                        os.remove(f)
                except Exception:                    # noqa: BLE001
                    pass
        except Exception:                            # noqa: BLE001
            pass

    def multi_refresh(self):
        """刷新账号列表 + 状态 + 战绩。"""
        try:
            import glob
            import json as _json
            import multi_runner
            accounts = multi_runner.find_auths()
            live = {}
            for f in glob.glob(os.path.join(paths.PKTCAP, "telemetry", "live_*.json")):
                try:
                    d = _json.load(open(f, encoding="utf-8"))
                    uid = str(d.get("uid"))
                    live[uid] = d
                except Exception:                    # noqa: BLE001
                    continue
            # 今日战绩
            import collections
            stats = collections.defaultdict(lambda: {"n": 0, "w": 0, "l": 0})
            try:
                import telemetry
                for m in telemetry.load_matches(limit=2000):
                    if str(m.get("ts", ""))[:10] != time.strftime("%Y-%m-%d"):
                        continue
                    s = stats[str(m.get("my_uid"))]
                    s["n"] += 1
                    if m.get("result") == "win":
                        s["w"] += 1
                    elif m.get("result") == "lose":
                        s["l"] += 1
            except Exception:                        # noqa: BLE001
                pass

            for i in self.tv_multi.get_children():
                self.tv_multi.delete(i)
            for a in accounts:
                uid = str(a.get("uid"))
                d = live.get(uid)
                if d and time.time() - float(d.get("ts") or 0) < 25:
                    st = "对战中" if d.get("in_battle") else (d.get("state") or "在线")
                    mode = d.get("mode", "")
                else:
                    st, mode = "离线", ""
                s = stats.get(uid, {"n": 0, "w": 0, "l": 0})
                rate = ("%.0f%%" % (100.0 * s["w"] / s["n"])) if s["n"] else "-"
                self.tv_multi.insert("", "end", iid=uid,
                                     values=(uid, st, mode, s["n"],
                                             "%d/%d" % (s["w"], s["l"]), rate))
            self.multi_msg.configure(text="共 %d 个账号" % len(accounts))
        except Exception as e:                       # noqa: BLE001
            self.multi_msg.configure(text="刷新失败: %s" % e)

    def multi_start_all(self):
        try:
            if getattr(self, "multi", None):
                self.multi_stop_all()
            from multi_runner import MultiManager
            self.multi = MultiManager(mode=self.mode.get(), log=self.log_both)
            n = self.multi.start()
            self.log_both("多开启动：%d 个账号（%s）"
                          % (n, "3v3" if self.mode.get() == 1 else "6v6"))
            self.multi_refresh()
        except Exception as e:                       # noqa: BLE001
            self.log_both("多开启动失败: %s" % e)

    def multi_stop_all(self):
        try:
            if getattr(self, "multi", None):
                self.multi.stop()
                self.log_both("多开已停止")
            self.multi = None
            self._cleanup_live()
            self.multi_refresh()
        except Exception as e:                       # noqa: BLE001
            self.log_both("多开停止失败: %s" % e)

    # ---------------- 资讯页
    def _build_info(self):
        p = self.tab_info
        box = tk.Frame(p, bg=BG2, padx=16, pady=14)
        box.pack(fill="x", padx=14, pady=12)
        tk.Label(box, text="运营数据", bg=BG2, fg="#ffffff",
                 font=("Microsoft YaHei", 11, "bold")).pack(anchor="w")
        self.lbl_info = tk.Label(box, text="—", bg=BG2, fg=FG,
                                 font=("Microsoft YaHei", 10), justify="left")
        self.lbl_info.pack(anchor="w", pady=8)
        row = tk.Frame(box, bg=BG2)
        row.pack(anchor="w")
        ttk.Button(row, text="打开管理后台", command=self.on_dashboard).pack(side="left")
        ttk.Button(row, text="刷新", command=self.refresh_info).pack(side="left", padx=8)

    # ---------------------------------------------------------------- 数据
    def _load_packages(self):
        self.lst_pkg.delete(0, "end")
        try:
            from report.script_policy import list_packages
            for p in list_packages():
                self.lst_pkg.insert("end", os.path.basename(p))
            self.pkgs = list_packages()
        except Exception as e:                       # noqa: BLE001
            self.pkgs = []
            self.lst_pkg.insert("end", "读取方案失败: %s" % e)

    def _selected_pkg(self):
        sel = self.lst_pkg.curselection()
        if not sel:
            return None
        try:
            return self.pkgs[sel[0]]
        except Exception:                            # noqa: BLE001
            return None

    def set_pkg_mode(self, mode):
        pkg = self._selected_pkg()
        if not pkg:
            self.log_both("请先在列表里选中一个方案")
            return
        self.cfg_pkg = getattr(self, "cfg_pkg", {})
        self.cfg_pkg[mode] = pkg
        name = os.path.basename(pkg)
        if mode == 2:
            self.lbl_pkg.configure(
                text="当前 6V6 方案：%s    当前 3V3 方案：%s"
                     % (name, os.path.basename(self.cfg_pkg.get(1, "")) or "—"))
        else:
            self.lbl_pkg.configure(
                text="当前 6V6 方案：%s    当前 3V3 方案：%s"
                     % (os.path.basename(self.cfg_pkg.get(2, "")) or "—", name))
        self.log_both("已设置 %s 方案：%s" % ("6V6" if mode == 2 else "3V3", name))
        if self.runner and self.runner.running:
            self.runner.reload_rules(pkg)

    def _refresh_cred(self):
        try:
            cfg = load_cfg()
            ok = bool(cfg.get("refresh_token"))
            self.lbl_cred.configure(text=("已保存（%s）" % cfg.get("uid", "")) if ok else "未登录")
        except Exception:                            # noqa: BLE001
            self.lbl_cred.configure(text="未登录")

    # ---------------------------------------------------------------- 登录
    def _account_files(self):
        import glob
        cap = paths.CAPTURE
        files = []
        for pat in ("seer_auth.enc", "seer_auth_*.enc", "seer_auth.json", "seer_auth_*.json"):
            files.extend(glob.glob(os.path.join(cap, pat)))
        out = []
        for f in sorted(set(files)):
            if f.endswith("seer_auth.enc") or f.endswith("seer_auth.json"):
                continue
            try:
                import secure_store
                cfg = secure_store.load(path=f[:-4]) if f.endswith(".enc") else {}
                uid = (cfg or {}).get("uid") or ""
            except Exception:                        # noqa: BLE001
                uid = ""
            out.append((os.path.basename(f), uid))
        return out

    def _refresh_account_list(self):
        """刷新"添加账号"面板里的账号清单（含活动号 + 重复 uid 提示）。"""
        try:
            rows = []
            # 活动号
            try:
                cfg = load_cfg() or {}
                if cfg.get("uid"):
                    rows.append((("seer_auth.enc"), str(cfg.get("uid")), True))
            except Exception:                        # noqa: BLE001
                pass
            seen = {u for _n, u, _a in rows if u}
            for name, uid in self._account_files():
                dup = " ⚠重复" if uid and uid in seen else ""
                rows.append((name, uid or "(读取失败)", False))
                if uid:
                    seen.add(uid)
            self.lst_accounts.delete(0, "end")
            for name, uid, active in rows:
                tag = "（当前）" if active else ""
                self.lst_accounts.insert(
                    "end", "%-22s uid=%-12s%s" % (name, uid, tag))
            n = len({u for _n, u, _a in rows if u and u.isdigit()})
            self.lbl_add_state.configure(
                text="已有 %d 个独立账号%s" % (n, "" if n >= 2 else "，互配需要至少 2 个"))
        except Exception:                            # noqa: BLE001
            pass

    def _switch_account(self):
        """切换活动号：把选中的号设为活动槽。

        注意：不再直接复制文件覆盖（那样会把源号的一次性凭据拷成两份，
        两边各自轮换后必有一方登录失败）。改为：把它写到活动槽，
        并记录 _active_slot，后续该号的 token 轮换会写回它自己的文件。
        """
        try:
            name = self.cmb_acc.get()
            if not name:
                self.log_both("请选择要切换的账号")
                return
            if self.runner and self.runner.running:
                self.log_both("对战中不能切换账号，请先停止对战")
                return
            src = os.path.join(paths.CAPTURE, name)
            if not os.path.exists(src):
                self.log_both("账号文件不存在：%s" % name)
                return
            import secure_store
            prefix = src[:-4] if name.endswith(".enc") else (
                src[:-5] if name.endswith(".json") else src)
            cfg = secure_store.load(path=prefix) or {}
            if not cfg:
                self.log_both("读取账号失败：%s" % name)
                return
            # 写活动槽（活动槽副本仅用于单号启动，本源仍在它自己的文件）
            save_cfg({k: v for k, v in cfg.items() if not str(k).startswith("_")})
            self._active_slot = prefix
            self._refresh_cred()
            self.log_both("已切换账号：%s（uid=%s，重启对战后生效）"
                          % (name, cfg.get("uid", "")))
        except Exception as e:                       # noqa: BLE001
            self.log_both("切换账号失败: %s" % e)

    def on_verify(self):
        def work():
            try:
                cfg = load_cfg()
                tok, err = refresh_token(cfg)
                if tok:
                    self.log_both("凭据有效，token=%s…" % tok[:8])
                else:
                    self.log_both("凭据无效: %s" % err)
            except Exception as e:                   # noqa: BLE001
                self.log_both("验证异常: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    def on_login(self):
        self.btn_login.configure(state="disabled")
        threading.Thread(target=self._login_flow, daemon=True).start()

    def _login_flow(self, save_slot=""):
        cfg = {}
        try:
            cfg = load_cfg()
        except Exception:                            # noqa: BLE001
            cfg = {}
        # 加号模式：必须用新账号登录，不能用现有凭据「伪登录」
        if save_slot:
            cfg = {}
        if cfg.get("refresh_token"):
            tok, err = refresh_token(cfg)
            if tok:
                self.log_both("已用保存的凭据登录，token=%s…" % tok[:8])
                self._enable_start()
                self._refresh_cred()
                return
            self.log_both("凭据失效: %s" % err)
        self.log_both("首次登录：启动 MITM 代理，请在弹出的登录器里登录")
        self._set_add_state("正在启动抓取代理…")
        if not self._start_mitm():
            self.log_both("MITM 启动失败（需要管理员/端口占用）")
            self._set_add_state("抓取代理启动失败")
            self.root.after(0, lambda: self.btn_login.configure(state="normal"))
            return
        set_proxy(True)
        ts = time.time()
        self._set_add_state("代理已开启 → 请自己打开登录器并用【新账号】登录")
        # 不再自动拉起登录器：从本进程 Popen 官方登录器会「秒退(exit 0)」，
        # 必须由用户在自己的会话里手动打开（见 凭据失效恢复手册-2026-11-18.md:25）
        self._prompt_user_open_launcher()
        ok = False
        try:
            ok = self._wait_token(ts, save_slot=save_slot)
        finally:
            # 无论正常结束还是异常，都必须关代理，否则整机断网
            set_proxy(False)
        if ok:
            self._enable_start()
            self._refresh_cred()
            self._set_add_state("✅ 添加成功")
        else:
            self.log_both("未抓到凭据（超时）")
            self._set_add_state("❌ 超时未抓到凭据（登录器是否已处于登录状态？先完全退出再重试）")
            self.root.after(0, lambda: self.btn_login.configure(state="normal"))

    def _prompt_user_open_launcher(self):
        """提示用户手动打开登录器（自动 Popen 的实例会秒退，实测无效）。"""
        try:
            if os.path.exists(LAUNCHER):
                self.log_both("请【手动打开】登录器：%s" % LAUNCHER)
                self.log_both("登录【新账号】成功后停在登录器首页，不要点开始游戏")
                self.log_both("（已帮你打开所在文件夹）")
                import subprocess
                subprocess.Popen(["explorer.exe", "/select,%s" % LAUNCHER])
            else:
                self.log_both("未找到登录器（%s），请手动打开你自己的登录器" % LAUNCHER)
        except Exception as e:                       # noqa: BLE001
            self.log_both("打开登录器目录失败: %s" % e)

    def _set_add_state(self, text):
        """线程安全地更新"添加账号"面板的状态文字。"""
        def _do():
            try:
                if hasattr(self, "lbl_add_state"):
                    self.lbl_add_state.configure(text=text)
            except Exception:                        # noqa: BLE001
                pass
        try:
            self.root.after(0, _do)
        except Exception:                            # noqa: BLE001
            pass

    def _start_mitm(self):
        import socket
        import subprocess
        if self.mitm_proc and self.mitm_proc.poll() is None:
            return True
        try:
            self.mitm_proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", MITM_SCRIPT, "-Port", "8899"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:                            # noqa: BLE001
            return False
        for _ in range(30):
            try:
                with socket.create_connection(("127.0.0.1", 8899), timeout=0.5):
                    return True
            except OSError:
                time.sleep(0.5)
        return False

    def _wait_token(self, since, timeout=420, save_slot=""):
        import re
        seen = set()
        end = time.time() + timeout
        while time.time() < end:
            if os.path.isdir(BODY_DIR):
                for f in os.listdir(BODY_DIR):
                    if "account-co" not in f or not f.endswith(".bin") or f in seen:
                        continue
                    seen.add(f)
                    try:
                        data = open(os.path.join(BODY_DIR, f), "rb").read()
                    except OSError:
                        continue
                    i = data.find(b"{")
                    if i < 0:
                        continue
                    try:
                        obj, _ = json.JSONDecoder().raw_decode(
                            data[i:].decode("utf-8", "ignore"))
                    except Exception:                # noqa: BLE001
                        continue
                    d = (obj.get("data") or {}) if isinstance(obj, dict) else {}
                    tok, rt = d.get("token"), d.get("refresh_token")
                    if tok and rt and re.fullmatch(r"[0-9a-f]{32}", tok):
                        cfg = {"uid": str(d.get("uid") or self.ent_uid.get().strip()),
                               "refresh_token": rt,
                               "duid": "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
                               "appid": "20210906002",
                               "updated": time.strftime("%Y-%m-%dT%H:%M")}
                        if save_slot:
                            # 加号：写到新槽，且同一个号不允许重复占槽
                            try:
                                import secure_store as _ss
                                for _f in glob.glob(os.path.join(
                                        paths.CAPTURE, "seer_auth_*.enc")):
                                    try:
                                        _o = _ss.load(path=_f[:-4]) or {}
                                    except Exception:     # noqa: BLE001
                                        _o = {}
                                    if str(_o.get("uid")) == cfg["uid"]:
                                        self.log_both(
                                            "该账号已存在（%s），不重复添加"
                                            % os.path.basename(_f))
                                        return True
                            except Exception:              # noqa: BLE001
                                pass
                            save_cfg(cfg, path=save_slot)
                            self.log_both("已保存新账号凭据 uid=%s → %s.enc"
                                          % (cfg["uid"], os.path.basename(save_slot)))
                        else:
                            save_cfg(cfg)
                            self.log_both("已保存凭据 uid=%s" % cfg["uid"])
                        return True
            time.sleep(0.5)
        return False

    def _enable_start(self):
        def _do():
            self.btn_login.configure(state="normal")
            self.btn_3v3.configure(state="normal")
            self.btn_6v6.configure(state="normal")
        self.root.after(0, _do)

    def _next_account_slot(self, start=2):
        """返回下一个空闲的账号槽路径前缀（不含 .enc），如 ...\\capture\\seer_auth_2。"""
        cap = paths.CAPTURE
        n = int(start)
        taken = set()
        for pat in ("seer_auth*.enc", "seer_auth*.json"):
            for f in glob.glob(os.path.join(cap, pat)):
                m = os.path.basename(f)
                if m in ("seer_auth.enc", "seer_auth.json", "seer_auth.enc.bak"):
                    continue
                import re as _re
                mm = _re.search(r"seer_auth_(\d+)", m)
                if mm:
                    taken.add(int(mm.group(1)))
        while n in taken:
            n += 1
        return os.path.join(cap, "seer_auth_%d" % n)

    def on_add_account(self):
        """加号：抓到的新凭据必须落到新槽，绝不覆盖现有号（2026-11-19 丢号事故）。"""
        try:
            if getattr(self, "_adding_account", False):
                self.log_both("正在添加账号中，请稍候…")
                return
            slot = self._next_account_slot()
            self._adding_account = True
            try:
                self.btn_add_acc.configure(state="disabled", text="等待登录…")
            except Exception:                        # noqa: BLE001
                pass
            try:
                self.lbl_add_state.configure(
                    text="等待用【新账号】在登录器里登录…（目标 %s）"
                         % os.path.basename(slot))
            except Exception:                        # noqa: BLE001
                pass
            self.log_both("加号向导：请用【新账号】登录一次，结果写入 %s.enc"
                          % os.path.basename(slot))
            threading.Thread(target=self._add_account_flow, args=(slot,),
                             daemon=True).start()
        except Exception as e:                       # noqa: BLE001
            self.log_both("加号向导异常: %s" % e)
            self._reset_add_button()

    def _reset_add_button(self):
        self._adding_account = False
        try:
            self.btn_add_acc.configure(state="normal", text="开始添加账号")
        except Exception:                            # noqa: BLE001
            pass

    def _add_account_flow(self, slot):
        """后台线程：跑加号流程，结束后复位按钮并刷新清单。"""
        try:
            self._login_flow(save_slot=slot)
        except Exception as e:                       # noqa: BLE001
            self.log_both("添加账号失败: %s" % e)
        finally:
            def _done():
                self._reset_add_button()
                self._refresh_account_list()
                try:
                    _accs = [n for n, _u in self._account_files()]
                    self.cmb_acc["values"] = _accs or ["(无其他账号)"]
                    if _accs:
                        self.cmb_acc.set(_accs[0])
                except Exception:                    # noqa: BLE001
                    pass
            try:
                self.root.after(0, _done)
            except Exception:                        # noqa: BLE001
                _done()

    # ---------------------------------------------------------------- 对战
    def on_start(self, mode=None):
        if self.runner and self.runner.running:
            return
        mode = mode if mode is not None else self.mode.get()
        from peak_runner import PeakRunner
        import peak_runner as _pr
        try:
            _pr.BASE_INTERVAL_MS = max(50, int(self.interval.get()))
            self.log_both("出招间隔（拟人）：%d ms ±35%%" % _pr.BASE_INTERVAL_MS)
        except Exception:                            # noqa: BLE001
            pass
        # 若已切换到某个副号，单号启动必须用它自己的凭据（含 _file，轮换才写回本源）
        _slot = getattr(self, "_active_slot", "") or ""
        _start_cfg = None
        if _slot and os.path.basename(_slot) not in ("seer_auth", ""):
            try:
                import secure_store as _ss
                _c = _ss.load(path=_slot) or {}
                if _c.get("refresh_token") and _c.get("uid"):
                    _c["_file"] = _slot + ".enc"
                    _start_cfg = _c
                    self.log_both("使用账号 %s（uid=%s）"
                                  % (os.path.basename(_slot), _c.get("uid")))
            except Exception:                        # noqa: BLE001
                _start_cfg = None
        self.runner = PeakRunner(log=self.log_both, mode=mode, cfg=_start_cfg)
        pkg = getattr(self, "cfg_pkg", {}).get(mode) or self._selected_pkg()
        try:
            if pkg and self.runner.brain:
                self.runner.reload_rules(pkg)
        except Exception:                            # noqa: BLE001
            pass
        if not self._check_official_client():
            self.log_both("已取消：官方客户端正在运行，用户选择不继续")
            return
        # 释放背包工具占用的连接
        try:
            _t = getattr(self, "_bag_tool", None)
            if _t:
                _t.close()
                self._bag_tool = None
                self.log_both("已释放背包连接（避免顶号）")
        except Exception:                            # noqa: BLE001
            pass
        self.runner.start()
        self.log_both("开始 %s 对战" % ("3v3" if mode == 1 else "6v6"))
        self.btn_3v3.configure(state="disabled")
        self.btn_6v6.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while self.runner and self.runner.running:
            time.sleep(1)
        def _do():
            self.btn_3v3.configure(state="normal")
            self.btn_6v6.configure(state="normal")
            self.btn_stop.configure(state="disabled")
        self.root.after(0, _do)
        self.log_both("对战已停止")

    def on_stop(self):
        if self.runner:
            self.runner.stop()
        self.log_both("用户点击停止")

    def on_apply_lineup(self):
        """按当前模式对应的阵容预设，真正修改出战队。"""
        import threading
        if self._guard_tip("一键换精灵"):
            return
        mode = self.mode.get()
        import lineup as lu
        names = lu.order_key(lu.load(), mode)
        if not names:
            self.log_both("阵容预设为空，请先点「%s 换精灵」设置"
                          % ("3V3" if mode == 1 else "6V6"))
            return
        self.log_both("一键换精灵：目标 %s" % " / ".join(names))

        def work():
            try:
                from lineup_tool import LineupTool
                t = LineupTool(log=self.log_both)
                ok, err = t.connect()
                if not ok:
                    self.log_both("连接失败: %s" % err)
                    return
                self.bag = list(t.bag1)
                swaps = t.plan(names)
                if not swaps:
                    self.log_both("当前阵容已符合预设，无需交换")
                    return
                for _a, _b, d in swaps:
                    self.log_both("  计划：" + d)
                if t.apply(swaps):
                    self.log_both("✅ 一键换精灵完成（%d 次交换）" % len(swaps))
                else:
                    self.log_both("⚠ 部分交换失败")
                t.close()
            except Exception as e:                   # noqa: BLE001
                self.log_both("一键换精灵异常: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    def on_reload(self):
        pkg = (getattr(self, "cfg_pkg", {}).get(self.mode.get())
               or self._selected_pkg())
        if self.runner and self.runner.running:
            self.runner.reload_rules(pkg or "")
        else:
            self.log_both("当前未在对战中")

    # ---------------------------------------------------------------- 界面刷新
    _STATE_COLORS = {
        "idle": "#7b93ab", "login": "#4a9eff", "queue": "#d0b45a",
        "battle": "#4fd47a", "rest": "#b07de0", "error": "#ff7d7d",
    }

    def _set_light(self, kind, text):
        """顶栏状态灯：颜色 + 文案。"""
        color = self._STATE_COLORS.get(kind, FG2)
        try:
            self.state_lbl.configure(text="● " + text, fg=color)
        except Exception:                            # noqa: BLE001
            pass

    def _float_damage(self, text, color):
        """画布上飘伤害数字（向上飘 + 渐隐）。"""
        try:
            c = self.fx
            c.delete("all")
            item = c.create_text(c.winfo_width() // 2, 20, text=text,
                                 fill=color, font=("Microsoft YaHei", 10, "bold"))
            steps = 12

            def step(i=0):
                if i >= steps:
                    try:
                        c.delete(item)
                    except Exception:                # noqa: BLE001
                        pass
                    return
                dy = -2 * (i + 1)
                c.move(item, 0, -2)
                if i == steps // 2:
                    c.itemconfigure(item, fill="#7b93ab")
                c.after(45, step, i + 1)
            step()
        except Exception:                            # noqa: BLE001
            pass

    def _refresh_live(self):
        """读取 runner 写的实时心跳，显示在顶栏状态。"""
        try:
            import glob
            import json as _json
            import paths
            files = glob.glob(os.path.join(paths.PKTCAP, "telemetry", "live_*.json"))
            best = None
            for f in files:
                try:
                    d = _json.load(open(f, encoding="utf-8"))
                except Exception:                    # noqa: BLE001
                    continue
                if best is None or float(d.get("ts") or 0) > float(best.get("ts") or 0):
                    best = d
            if not best:
                return
            age = time.time() - float(best.get("ts") or 0)
            if age > 30:
                self.state_lbl.configure(text="状态：离线（%d 秒无心跳）" % age, fg="#ff7d7d")
                return
            q = float(best.get("queue_sec") or 0)
            up = float(best.get("uptime_min") or 0)
            st = best.get("state") or "?"
            txt = "● %s ｜ %s ｜ 排队 %ds ｜ 运行 %.0f 分钟" % (st, best.get("mode", ""), q, up)
            self.state_lbl.configure(text=txt, fg="#4fd47a")
        except Exception:                            # noqa: BLE001
            pass

    def _tick(self):
        try:
            r = self.runner
            if r:
                w, l, d, rate = r.win_rate()
                self.card["total"].configure(text=str(w + l + d))
                self.card["rate"].configure(text="%.1f%%" % rate)
                self.card["wd"].configure(text="%d / %d" % (w, l))
                self.card["state"].configure(text=r.state)
                self._render_battle(getattr(r, "last_round", None))
        except Exception:                            # noqa: BLE001
            pass
        self._refresh_live()
        try:
            if int(time.time()) % 5 == 0 and hasattr(self, 'tv_multi'):
                self.multi_refresh()
        except Exception:                    # noqa: BLE001
            pass
        self.root.after(500, self._tick)

    def _avatar(self, pid, size=76):
        if pid in self._imgs:
            return self._imgs[pid]
        try:
            from PIL import Image, ImageTk
            path = os.path.join(PET_IMG, "%d.png" % int(pid))
            if not os.path.exists(path):
                self._imgs[pid] = None
                return None
            im = Image.open(path).convert("RGBA")
            im.thumbnail((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            self._imgs[pid] = ph
            return ph
        except Exception:                            # noqa: BLE001
            self._imgs[pid] = None
            return None

    def _render_battle(self, r):
        if not r:
            return
        # 对局面板
        try:
            served = r.get("served") or {}
            my_left = served.get("my") if served.get("my") is not None else "-"
            op_left = served.get("opp") if served.get("opp") is not None else "-"
            self.pos_lbl.configure(
                text="我方剩余 %s ｜ 对手剩余 %s ｜ 第 %s 回合"
                     % (my_left, op_left, r.get("round", 0)))
        except Exception:                            # noqa: BLE001
            pass
        my, opp = r.get("my") or {}, r.get("opp") or {}
        self.round_lbl.configure(text="第 %s 回合" % r.get("round", 0))
        p = self._avatar(my.get("pid"))
        if p:
            self.img_my.configure(image=p)
            self.img_my.image = p
        self.lbl_my.configure(text="%s\nHP %s/%s\n%s" % (my.get("name", "?"), my.get("hp", 0),
                                                         my.get("maxhp", 0), my.get("skill", "")))
        p = self._avatar(opp.get("pid"))
        if p:
            self.img_opp.configure(image=p)
            self.img_opp.image = p
        self.lbl_opp.configure(text="%s\nHP %s/%s\n%s" % (opp.get("name", "?"), opp.get("hp", 0),
                                                          opp.get("maxhp", 0), opp.get("skill", "")))

    def refresh_info(self):
        try:
            import telemetry
            s = telemetry.summary()
            self.lbl_info.configure(text="总局数 %d ｜ 胜 %d 负 %d 平 %d ｜ 胜率 %.1f%%\n"
                                         "平均回合 %.1f ｜ 对手数 %d ｜ 内配局 %d"
                                    % (s["total"], s["win"], s["lose"], s["draw"], s["rate"],
                                       s["avg_rounds"], len(s.get("top_opponents") or []),
                                       s.get("inner_matches", 0)))
        except Exception as e:                       # noqa: BLE001
            self.lbl_info.configure(text="读取失败: %s" % e)

    # ---------------------------------------------------------------- 日志
    _DEBUG_PAT = ("[S2C]", "cmd=", "len=", "body=", "初始化帧", "补发初始化")

    def _is_debug(self, msg):
        return any(p in msg for p in self._DEBUG_PAT)

    def _log_tag(self, msg):
        if "胜利" in msg or "成功" in msg:
            return "ok"
        if "失败" in msg or "禁赛" in msg or "封号" in msg or "处罚" in msg:
            return "err"
        if "掉线" in msg or "断开" in msg or "超时" in msg or "冷却" in msg:
            return "warn"
        return "info"

    def log_both(self, msg):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

        debug = getattr(self, "var_debug", None)
        try:
            show_debug = bool(debug.get()) if debug is not None else True
        except Exception:                            # noqa: BLE001
            show_debug = True
        if not show_debug and self._is_debug(msg):
            skip_ui = True
        else:
            skip_ui = False
        tag = self._log_tag(msg)

        def _do():
            if skip_ui:
                return
            for w in (getattr(self, "txt_battle", None), getattr(self, "log_login", None)):
                if w is None:
                    continue
                try:
                    w.configure(state="normal")
                    w.insert("end", line + "\n", tag)
                    w.see("end")
                except Exception:                    # noqa: BLE001
                    pass
        try:
            self.root.after(0, _do)
        except Exception:                            # noqa: BLE001
            pass
        # 托盘通知
        try:
            if getattr(self, "tray", None):
                self.tray.feed_log(line)
        except Exception:                            # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 其他
    def open_peak_dir(self):
        try:
            os.startfile(PEAK_ROOT)
        except Exception as e:                       # noqa: BLE001
            self.log_both("打开目录失败: %s" % e)

    def open_log(self):
        try:
            os.startfile(LOG_FILE)
        except Exception as e:                       # noqa: BLE001
            self.log_both("打开日志失败: %s" % e)

    def import_package(self):
        p = filedialog.askopenfilename(title="选择脚本包 zip", filetypes=[("ZIP", "*.zip")])
        if not p:
            return
        self.log_both("导入脚本包: %s" % p)

    def show_lineup(self, mode=None):
        self.edit_lineup(mode if mode is not None else self.mode.get())

    _OFFICIAL_PROCS = ("Seer", "SeerLauncher", "SeerClient", "taomee")

    def _official_running(self):
        """检测官方客户端/登录器是否在运行。"""
        try:
            import subprocess
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or ""
            hits = []
            for line in out.splitlines():
                name = (line.split(",")[0] or "").strip('"')
                for p in self._OFFICIAL_PROCS:
                    if name.lower().startswith(p.lower()):
                        hits.append(name)
                        break
            return sorted(set(hits))
        except Exception:                            # noqa: BLE001
            return []

    def _check_official_client(self):
        """检查官方客户端；返回 True 表示可以继续。"""
        hits = self._official_running()
        if not hits:
            return True
        import tkinter.messagebox as mb
        msg = ("检测到官方客户端/登录器正在运行：\n\n  %s\n\n"
               "同时使用会互相顶号（双方都会掉线）。\n"
               "建议先关闭官方客户端，再让本工具登录。\n\n"
               "仍要继续吗？" % "、".join(hits))
        try:
            return mb.askyesno("顶号风险", msg, parent=self.root)
        except Exception:                            # noqa: BLE001
            return False

    def _busy_reason(self):
        """返回非空字符串表示当前不可做独立登录操作（防顶号）。"""
        r = getattr(self, "runner", None)
        if r and getattr(r, "running", False):
            if getattr(r, "in_battle", False):
                return "对战中"
            return "挂机运行中（排队/对战中）"
        # 再查心跳文件（可能是 CLI 进程在跑）
        try:
            import glob
            import json as _json
            for f in glob.glob(os.path.join(paths.PKTCAP, "telemetry", "live_*.json")):
                d = _json.load(open(f, encoding="utf-8"))
                if time.time() - float(d.get("ts") or 0) < 20:
                    if d.get("in_battle"):
                        return "对战中（pid %s）" % d.get("pid")
                    return "挂机运行中（pid %s）" % d.get("pid")
        except Exception:                            # noqa: BLE001
            pass
        return ""

    def _guard_tip(self, label):
        """统一提示；返回 True 表示被拦。"""
        reason = self._busy_reason()
        if reason:
            msg = "⚠ 当前%s，不能%s（会顶号）" % (reason, label)
            self.log_both(msg)
            try:
                self.bag_msg.configure(text=msg)
            except Exception:                        # noqa: BLE001
                pass
            return True
        return False

    def _bag_avatar(self, pid, size=32):
        """加载精灵头像（带缓存，必须保留引用防 GC）。"""
        try:
            key = int(pid or 0)
            cache = getattr(self, "_bag_imgs", None)
            if cache is None:
                cache = self._bag_imgs = {}
            if key in cache:
                return cache[key]
            from PIL import Image, ImageTk
            p = os.path.join(PET_IMG, "%d.png" % key)
            if not os.path.exists(p):
                cache[key] = ""
                return ""
            im = Image.open(p).convert("RGBA")
            im.thumbnail((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            cache[key] = ph
            return ph
        except Exception:                            # noqa: BLE001
            return ""

    def open_bag_window(self):
        """背包阵容：读取 43706，展示出战/仓库，支持更换精灵（41467）。"""
        import threading
        if getattr(self, "bag_win", None) and self.bag_win.winfo_exists():
            self.bag_win.lift()
            return
        win = tk.Toplevel(self.root)
        self.bag_win = win
        win.title("背包阵容")
        win.geometry("1040x640")
        win.configure(bg=BG)

        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=10, pady=8)
        tk.Label(top, text="背包阵容（43706）", bg=BG, fg=FG,
                 font=("Microsoft YaHei", 10, "bold")).pack(side="left")
        self.btn_bag_read = ttk.Button(top, text="一键读取仓库", style="Accent.TButton",
                                       command=lambda: self._bag_read(win))
        self.btn_bag_read.pack(side="left", padx=10)
        self.bag_msg = tk.Label(top, text="", bg=BG, fg=FG2,
                                font=("Microsoft YaHei", 9))
        self.bag_msg.pack(side="left", padx=8)

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=10)

        try:
            _st = ttk.Style()
            _st.configure("Bag.Treeview", rowheight=40)
        except Exception:                            # noqa: BLE001
            pass
        cols = ("名字", "等级", "HP", "技能数", "catchTime")
        def make_tree(parent, title):
            tk.Label(parent, text=title, bg=BG, fg=FG2,
                     font=("Microsoft YaHei", 9)).pack(anchor="w")
            tv = ttk.Treeview(parent, columns=cols, show="tree headings",
                              height=12, style="Bag.Treeview")
            tv.heading("#0", text="头像")
            tv.column("#0", width=56, anchor="center")
            for c, w in zip(cols, (150, 50, 70, 60, 110)):
                tv.heading(c, text=c)
                tv.column(c, width=w, anchor="w")
            tv.pack(fill="both", expand=True, pady=(2, 8))
            return tv

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        self.tv_bag1 = make_tree(left, "出战阵容（6）")
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.tv_bag2 = make_tree(right, "仓库")

        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=10, pady=6)
        ttk.Button(bar, text="更换精灵（仓库 → 出战选中位）",
                   command=lambda: self._bag_swap()).pack(side="left")
        tk.Label(bar, text="提示：交换生效可能需要重新登录/进入战斗后刷新",
                 bg=BG, fg=FG2, font=("Microsoft YaHei", 8)).pack(side="left", padx=10)

    def _bag_read(self, win):
        import threading
        if self._guard_tip("读取仓库"):
            return
        self.bag_msg.configure(text="读取中…")
        self.btn_bag_read.configure(state="disabled")

        def work():
            try:
                from lineup_tool import LineupTool
                tool = LineupTool(log=self.log_both)
                ok, err = tool.connect()
                if not ok:
                    self.root.after(0, lambda: self.bag_msg.configure(text="连接失败: %s" % err))
                    return
                self._bag_tool = tool
                bag1 = list(tool.bag1)
                bag2 = list(tool.bag2)

                def fill():
                    for tv, rows in ((self.tv_bag1, bag1), (self.tv_bag2, bag2)):
                        for i in tv.get_children():
                            tv.delete(i)
                        det = getattr(tool, "pet_detail", {}) or {}
                        for ct, pid, slot, name in rows:
                            d = det.get(int(ct), {})
                            img = self._bag_avatar(d.get("pid") or pid)
                            if img:
                                tv.insert("", "end", iid=str(ct), image=img,
                                          values=(name, d.get("level", "-"),
                                                  d.get("hp", "-"),
                                                  d.get("skills", "-"), ct))
                            else:
                                tv.insert("", "end", iid=str(ct),
                                          values=(name, d.get("level", "-"),
                                                  d.get("hp", "-"),
                                                  d.get("skills", "-"), ct))
                    self.bag_msg.configure(text="出战 %d 只 / 仓库 %d 只"
                                                % (len(bag1), len(bag2)))
                    self.btn_bag_read.configure(state="normal")
                self.root.after(0, fill)
            except Exception as e:                   # noqa: BLE001
                self.root.after(0, lambda: self.bag_msg.configure(text="异常: %s" % e))
                self.root.after(0, lambda: self.btn_bag_read.configure(state="normal"))
        threading.Thread(target=work, daemon=True).start()

    def _bag_swap(self):
        if self._guard_tip("更换精灵"):
            return
        tool = getattr(self, "_bag_tool", None)
        if not tool:
            self.bag_msg.configure(text="请先点「一键读取仓库」")
            return
        s1 = self.tv_bag1.selection()
        s2 = self.tv_bag2.selection()
        if not s1 or not s2:
            self.bag_msg.configure(text="请在左右两侧各选中一只精灵")
            return
        ct1, ct2 = int(s1[0]), int(s2[0])
        try:
            body = ((1).to_bytes(4, "big") + ct1.to_bytes(4, "big")
                    + ct2.to_bytes(4, "big"))
            tool.client.send(41467, body)
            self.log_both("更换精灵：出战 %d ⇄ 仓库 %d（41467 已发送）" % (ct1, ct2))
            self.bag_msg.configure(text="已发送交换请求，点「一键读取仓库」验证")
        except Exception as e:                       # noqa: BLE001
            self.bag_msg.configure(text="发送失败: %s" % e)

    def edit_lineup(self, mode):
        """阵容预设编辑器：左侧候选精灵，右侧出战顺序。"""
        import lineup as lu
        win = tk.Toplevel(self.root)
        win.title("阵容预设（%s）" % ("3v3" if mode == 1 else "6v6"))
        win.geometry("720x520")
        win.configure(bg=BG)

        pkg = getattr(self, "cfg_pkg", {}).get(mode) or self._selected_pkg()
        cands = lu.candidates(pkg or "")
        data = lu.load()
        key = "3v3" if mode == 1 else "6v6"
        chosen = list(data.get(key) or [])

        tk.Label(win, text="从左侧候选双击加入 → 右侧为出战时序（越靠上越优先）",
                 bg=BG, fg=FG2, font=("Microsoft YaHei", 9)).pack(pady=6)

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=10)

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="候选精灵", bg=BG, fg=FG).pack(anchor="w")
        lb1 = tk.Listbox(left, bg=BG2, fg=FG, relief="flat", selectbackground=ACC,
                         selectforeground="#04121f")
        lb1.pack(fill="both", expand=True)
        for n in cands:
            lb1.insert("end", n)

        mid = tk.Frame(body, bg=BG)
        mid.pack(side="left", padx=8, fill="y")
        def add(_e=None):
            sel = lb1.curselection()
            if sel:
                n = lb1.get(sel[0])
                lb2.insert("end", n)
        def remove():
            sel = lb2.curselection()
            if sel:
                lb2.delete(sel[0])
        def up():
            sel = lb2.curselection()
            if sel and sel[0] > 0:
                i = sel[0]
                v = lb2.get(i)
                lb2.delete(i)
                lb2.insert(i - 1, v)
                lb2.select_set(i - 1)
        def down():
            sel = lb2.curselection()
            if sel and sel[0] < lb2.size() - 1:
                i = sel[0]
                v = lb2.get(i)
                lb2.delete(i)
                lb2.insert(i + 1, v)
                lb2.select_set(i + 1)
        tk.Button(mid, text="加入 →", bg=BG3, fg=FG, relief="flat",
                  command=add).pack(pady=3, fill="x")
        tk.Button(mid, text="← 移除", bg=BG3, fg=FG, relief="flat",
                  command=remove).pack(pady=3, fill="x")
        tk.Button(mid, text="↑ 上移", bg=BG3, fg=FG, relief="flat",
                  command=up).pack(pady=3, fill="x")
        tk.Button(mid, text="↓ 下移", bg=BG3, fg=FG, relief="flat",
                  command=down).pack(pady=3, fill="x")

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        tk.Label(right, text="出战时序（首发在最上）", bg=BG, fg=FG).pack(anchor="w")
        lb2 = tk.Listbox(right, bg=BG2, fg=FG, relief="flat", selectbackground=ACC,
                         selectforeground="#04121f")
        lb2.pack(fill="both", expand=True)
        for n in chosen:
            lb2.insert("end", n)
        lb1.bind("<Double-Button-1>", add)

        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=10, pady=8)
        def save_it():
            data = lu.load()
            data[key] = [lb2.get(i) for i in range(lb2.size())]
            lu.save(data)
            self.log_both("阵容预设已保存（%s）：%s"
                          % (key, " > ".join(data[key]) or "空"))
            win.destroy()
        tk.Button(bar, text="保存", bg=ACC, fg="#04121f", relief="flat",
                  command=save_it).pack(side="right", padx=4)
        tk.Button(bar, text="取消", bg=BG3, fg=FG, relief="flat",
                  command=win.destroy).pack(side="right")

    def about(self):
        messagebox.showinfo("关于", "sanfeng巅峰助手 v2.1.0.0\n\n"
                                    "自建协议客户端：直连游戏服，无需点界面\n"
                                    "脚本规范 v1.0：兼容重聚格式\n"
                                    "内置规则引擎（5 张表）+ BP 强度策略\n"
                                    "数据埋点 + 管理后台")

    THEMES = {
        "dark": {"bg": "#0f1720", "bg2": "#16222e", "bg3": "#1d2c3a",
                 "fg": "#cfdcea", "fg2": "#7b93ab"},
        "light": {"bg": "#f2f5f9", "bg2": "#ffffff", "bg3": "#e4eaf2",
                  "fg": "#1f2d3d", "fg2": "#5b6b7c"},
    }

    def _toggle_theme(self):
        cur = getattr(self, "theme_name", "dark")
        nxt = "light" if cur == "dark" else "dark"
        self._apply_theme(nxt)
        try:
            self.btn_theme.configure(text="深色" if nxt == "light" else "浅色")
        except Exception:                            # noqa: BLE001
            pass

    def _apply_theme(self, name):
        """递归重绘所有控件的底色/字色。"""
        try:
            p = self.THEMES.get(name) or self.THEMES["dark"]
            self.theme_name = name
            self.root.configure(bg=p["bg"])

            def walk(w):
                cls = w.winfo_class()
                try:
                    if cls in ("Frame", "Toplevel", "Canvas"):
                        w.configure(bg=p["bg2"] if cls != "Toplevel" else p["bg"])
                    elif cls in ("Label",):
                        w.configure(bg=p.get("bg2"), fg=p["fg"])
                    elif cls in ("Text", "Entry", "Listbox", "Spinbox"):
                        w.configure(bg=p["bg2"], fg=p["fg"],
                                    insertbackground=p["fg"])
                except Exception:                    # noqa: BLE001
                    pass
                for child in w.winfo_children():
                    walk(child)

            walk(self.root)
            self.log_both("主题已切换：%s" % ("深色" if name == "dark" else "浅色"))
        except Exception as e:                       # noqa: BLE001
            self.log_both("主题切换失败: %s" % e)

    def hide_to_tray(self):
        """关闭窗口 = 收进托盘（不退出进程）。"""
        try:
            self.root.withdraw()
            if getattr(self, "tray", None):
                self.tray.notify("仍在后台运行", "双击托盘图标可恢复窗口")
        except Exception:                            # noqa: BLE001
            pass

    def show_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:                            # noqa: BLE001
            pass

    def quit_app(self):
        try:
            if getattr(self, "runner", None):
                self.runner.stop()
        except Exception:                            # noqa: BLE001
            pass
        try:
            if getattr(self, "tray", None):
                self.tray.stop()
        except Exception:                            # noqa: BLE001
            pass
        try:
            self.root.destroy()
        except Exception:                            # noqa: BLE001
            pass

    def on_dashboard(self):
        import subprocess
        import webbrowser
        url = "http://127.0.0.1:8765"
        if not self._dash:
            try:
                script = os.path.join(_HERE, "dashboard.py")
                self._dash = subprocess.Popen([sys.executable, script, "--port", "8765"],
                                              stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL)
                self.log_both("管理后台已启动: %s" % url)
            except Exception as e:                   # noqa: BLE001
                self.log_both("后台启动失败: %s" % e)
                return
        try:
            webbrowser.open(url)
        except Exception:                            # noqa: BLE001
            pass

    def _auto_update_check(self):
        import threading

        def work():
            try:
                import script_store as st
                upd, new = st.check_updates(log=lambda m: None)
                if upd:
                    self.log_both("发现 %d 个方案可更新" % len(upd))
                if new:
                    self.log_both("发现 %d 个新方案" % len(new))
            except Exception:                        # noqa: BLE001
                pass
            finally:
                try:
                    self.root.after(6 * 3600 * 1000, self._auto_update_check)
                except Exception:                    # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()


_PROXY_MARK = "sanfeng_mitm_owned"


def proxy_is_ours(port=8899) -> bool:
    """判断当前系统代理是不是我们设的（避免误关用户自己的代理）。"""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        try:
            on = winreg.QueryValueEx(key, "ProxyEnable")[0]
            srv = str(winreg.QueryValueEx(key, "ProxyServer")[0])
        finally:
            winreg.CloseKey(key)
        return bool(on) and ("127.0.0.1:%d" % port) in srv
    except Exception:                                # noqa: BLE001
        return False


def set_proxy(enable: bool, port=8899):
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
                             0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1 if enable else 0)
        if enable:
            winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, "127.0.0.1:%d" % port)
        winreg.CloseKey(key)
        return True
    except Exception:                                # noqa: BLE001
        return False


def clear_stale_proxy(port=8899):
    """启动/退出时清理残留代理。

    2026-11-19 事故：GUI 被抓号流程中途强杀，系统代理残留 127.0.0.1:8899，
    整机断网。这里只清"指向我们端口的"代理，不动用户自己的代理设置。
    """
    try:
        if proxy_is_ours(port):
            set_proxy(False, port)
            return True
    except Exception:                                # noqa: BLE001
        pass
    return False


def main():
    # 启动即清理上次异常退出残留的代理，避免整机断网
    try:
        if clear_stale_proxy():
            print("[启动] 已清理残留的系统代理（上次异常退出）", flush=True)
    except Exception:                                # noqa: BLE001
        pass
    import atexit
    atexit.register(clear_stale_proxy)               # 正常退出也复位代理
    root = tk.Tk()
    app = App(root)

    def _on_close():
        clear_stale_proxy()
        try:
            root.destroy()
        except Exception:                            # noqa: BLE001
            pass

    try:
        root.protocol("WM_DELETE_WINDOW", lambda: (clear_stale_proxy(),
                                                   app.hide_to_tray()))
    except Exception:                                # noqa: BLE001
        pass
    root.mainloop()
    clear_stale_proxy()


if __name__ == "__main__":
    main()
