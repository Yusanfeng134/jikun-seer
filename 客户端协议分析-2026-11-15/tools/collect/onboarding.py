"""首次使用引导向导（4 步：激活 → 登录 → 选方案 → 开始）。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = "#0f1720"
BG2 = "#16222e"
BG3 = "#1d2c3a"
FG = "#cfdcea"
FG2 = "#7b93ab"
ACC = "#3f8cff"


class Wizard:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.step = 0
        self.win = tk.Toplevel(self.root)
        self.win.title("欢迎使用 sanfeng巅峰助手")
        self.win.geometry("680x600")
        self.win.configure(bg=BG)
        self.win.transient(self.root)
        self.win.grab_set()

        tk.Label(self.win, text="sanfeng巅峰助手", bg=BG, fg="#ffffff",
                 font=("Microsoft YaHei", 16, "bold")).pack(pady=(22, 2))
        tk.Label(self.win, text="4 步完成设置，之后一键挂机", bg=BG, fg=FG2,
                 font=("Microsoft YaHei", 9)).pack()

        self.title = tk.Label(self.win, text="", bg=BG, fg=ACC,
                              font=("Microsoft YaHei", 12, "bold"))
        self.title.pack(pady=(18, 6))

        bar = tk.Frame(self.win, bg=BG)
        bar.pack(side="bottom", fill="x", padx=24, pady=14)

        self.body = tk.Frame(self.win, bg=BG2, padx=18, pady=14)
        self.body.pack(side="top", fill="both", expand=True, padx=24)
        self.btn_prev = ttk.Button(bar, text="上一步", command=self.prev)
        self.btn_prev.pack(side="left")
        self.btn_next = ttk.Button(bar, text="下一步", style="Accent.TButton",
                                   command=self.next)
        self.btn_next.pack(side="right")
        ttk.Button(bar, text="跳过", command=self.finish).pack(side="right", padx=8)

        self.render()

    # ---------------------------------------------------------------- 步骤
    STEPS = [
        ("第 1 步 / 4：激活", "activation"),
        ("第 2 步 / 4：登录账号", "login"),
        ("第 3 步 / 4：选择方案", "package"),
        ("第 4 步 / 4：开始对战", "start"),
    ]

    def render(self):
        for w in self.body.winfo_children():
            w.destroy()
        label, key = self.STEPS[self.step]
        self.title.configure(text=label)
        self.btn_prev.configure(state="normal" if self.step > 0 else "disabled")
        self.btn_next.configure(text="完成" if self.step == len(self.STEPS) - 1
                                else "下一步")
        getattr(self, "_step_" + key)()

    def next(self):
        if self.step >= len(self.STEPS) - 1:
            self.finish()
            return
        self.step += 1
        self.render()

    def prev(self):
        if self.step > 0:
            self.step -= 1
            self.render()

    def finish(self):
        try:
            self.app._mark_onboarded()
        except Exception:                            # noqa: BLE001
            pass
        self.win.destroy()

    # ---------------------------------------------------------------- 各步
    def _step_activation(self):
        import licensing
        ok, msg, _info = licensing.status()
        tk.Label(self.body, text="授权状态：", bg=BG2, fg=FG2).pack(anchor="w")
        tk.Label(self.body, text=("✅ " + msg) if ok else ("⚠ " + str(msg)),
                 bg=BG2, fg=("#4fd47a" if ok else "#ff7d7d"),
                 font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(2, 10))

        tk.Label(self.body, text="本机机器码（发给作者获取激活码）：", bg=BG2,
                 fg=FG2).pack(anchor="w")
        row = tk.Frame(self.body, bg=BG2)
        row.pack(anchor="w", pady=(2, 12))
        self._mid = licensing.machine_id()
        tk.Label(row, text=self._mid, bg=BG3, fg="#7fe3ff", padx=10, pady=4,
                 font=("Consolas", 11, "bold")).pack(side="left")
        ttk.Button(row, text="复制",
                   command=lambda: (self.root.clipboard_clear(),
                                    self.root.clipboard_append(self._mid))
                   ).pack(side="left", padx=6)

        tk.Label(self.body, text="输入激活码：", bg=BG2, fg=FG2).pack(anchor="w")
        code = tk.Entry(self.body, width=64, bg=BG3, fg=FG, relief="flat")
        code.pack(anchor="w", pady=(2, 6))
        self._code_ent = code
        self._act_msg = tk.Label(self.body, text="", bg=BG2, fg=FG2)
        self._act_msg.pack(anchor="w", pady=(2, 0))
        ttk.Button(self.body, text="验证并激活", command=self._do_activate).pack(
            anchor="w", pady=10)

    def _do_activate(self):
        import licensing
        code = self._code_ent.get().strip()
        if not code:
            self._act_msg.configure(text="请粘贴激活码", fg="#ff7d7d")
            return
        ok, info = licensing.verify_key(code)
        if ok:
            licensing.save_license(code)
            self._act_msg.configure(text="✅ 激活成功，到期 %s" % info["expire"],
                                    fg="#4fd47a")
        else:
            self._act_msg.configure(text="❌ %s" % info, fg="#ff7d7d")

    def _step_login(self):
        import seer_client
        try:
            cfg = seer_client.load_cfg() or {}
        except Exception:                            # noqa: BLE001
            cfg = {}
        has = bool(cfg.get("refresh_token") or cfg.get("token"))
        tk.Label(self.body, text="账号状态：", bg=BG2, fg=FG2).pack(anchor="w")
        tk.Label(self.body,
                 text=("✅ 已保存凭据（uid %s），可直接开始" % cfg.get("uid")) if has
                 else "⚠ 尚未登录",
                 bg=BG2, fg=("#4fd47a" if has else "#ffb86b"),
                 font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(2, 12))

        tk.Label(self.body, text="说明：", bg=BG2, fg=FG2).pack(anchor="w")
        for line in ("1. 点下方「立即登录」，会启动抓取流程",
                     "2. 在弹出的登录器里登录一次（仅首次需要）",
                     "3. 之后凭据加密保存在本机，自动续期",
                     "⚠ 不要同时开官方客户端（会顶号）"):
            tk.Label(self.body, text=line, bg=BG2, fg=FG,
                     font=("Microsoft YaHei", 9), justify="left").pack(anchor="w")
        ttk.Button(self.body, text="立即登录", style="Accent.TButton",
                   command=lambda: self.app.on_login()).pack(anchor="w", pady=12)

    def _step_package(self):
        from report.script_policy import list_packages
        tk.Label(self.body, text="选择一个脚本方案（之后可随时切换）：",
                 bg=BG2, fg=FG2).pack(anchor="w")
        self.cmb = ttk.Combobox(self.body, width=50, state="readonly")
        try:
            self.cmb["values"] = [p.split("\\")[-1] for p in list_packages()]
            if self.cmb["values"]:
                self.cmb.set(self.cmb["values"][0])
        except Exception:                            # noqa: BLE001
            pass
        self.cmb.pack(anchor="w", pady=8)
        tk.Label(self.body, text="提示：方案决定出招/换人/Ban 选逻辑；"
                                 "可在「巅峰」页随时更换",
                 bg=BG2, fg=FG2, font=("Microsoft YaHei", 8)).pack(anchor="w")

    def _step_start(self):
        tk.Label(self.body, text="准备就绪！", bg=BG2, fg="#4fd47a",
                 font=("Microsoft YaHei", 12, "bold")).pack(anchor="w")
        for line in ("· 点「开始 3v3」或「开始 6v6」即可挂机",
                     "· 关闭窗口会收进托盘，后台继续运行",
                     "· 管理后台：资讯页 → 打开管理后台",
                     "· 快捷键：F5 开始 / F7 停止 / F8 后台"):
            tk.Label(self.body, text=line, bg=BG2, fg=FG,
                     font=("Microsoft YaHei", 9)).pack(anchor="w", pady=1)
        row = tk.Frame(self.body, bg=BG2)
        row.pack(anchor="w", pady=12)
        ttk.Button(row, text="开始 3v3", style="Accent.TButton",
                   command=lambda: (self.finish(), self.app.on_start(1))).pack(side="left")
        ttk.Button(row, text="开始 6v6", style="Accent.TButton",
                   command=lambda: (self.finish(), self.app.on_start(2))).pack(
                       side="left", padx=8)
