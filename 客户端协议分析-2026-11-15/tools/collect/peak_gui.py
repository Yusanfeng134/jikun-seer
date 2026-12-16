"""巅峰助手 GUI：登录后台 → 开始巅峰 → 自动对战 → 停止。

设计：
  - 有 refresh_token 时：点「登录后台」直接换 token + 登录，不弹登录器
  - 没有/失效时：自动开 MITM 代理 → 启动登录器 → 你在登录页登录一次 →
    自动抓取 refresh_token 保存 → 接管
  - 「开始巅峰」：进巅峰 → BP → 出招，循环到点「停止」
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from seer_client import CFG, load_cfg, refresh_token, save_cfg   # noqa: E402

BODY_DIR = r"C:\pktcap\mitm\bodies"
MITM_SCRIPT = os.path.join(_HERE, "mitm_proxy.ps1")
LAUNCHER = r"D:\SeerLauncher\SeerLauncher.exe"
PROXY_KEY = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"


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
    except Exception:                                    # noqa: BLE001
        return False


class App:
    def __init__(self, root):
        self.root = root
        root.title("巅峰助手（协议版）")
        root.geometry("620x520")
        self.runner = None
        self.multi = None
        self._dash = None
        self.mitm_proc = None

        frm = ttk.Frame(root, padding=10)
        frm.pack(fill="x")
        ttk.Label(frm, text="米米号").grid(row=0, column=0, sticky="w")
        self.ent_uid = ttk.Entry(frm, width=18)
        self.ent_uid.grid(row=0, column=1, padx=6)
        ttk.Label(frm, text="方案").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.cmb_pkg = ttk.Combobox(frm, width=28, state="readonly")
        self.cmb_pkg.grid(row=1, column=1, columnspan=3, sticky="w", padx=6, pady=(6, 0))
        try:
            from report.script_policy import default_package, list_packages
            pkgs = list_packages()
            self.cmb_pkg["values"] = pkgs
            self.cmb_pkg.set(default_package() if pkgs else "")
        except Exception:                                # noqa: BLE001
            pass

        ttk.Label(frm, text="密码（首次登录用）").grid(row=0, column=2, sticky="w")
        self.ent_pwd = ttk.Entry(frm, width=18, show="*")
        self.ent_pwd.grid(row=0, column=3, padx=6)

        cfg = {}
        try:
            cfg = load_cfg()
        except Exception:                                # noqa: BLE001
            pass
        if cfg.get("uid"):
            self.ent_uid.insert(0, cfg["uid"])

        btns = ttk.Frame(root, padding=(10, 0))
        btns.pack(fill="x")
        self.btn_login = ttk.Button(btns, text="登录后台", command=self.on_login)
        self.btn_login.pack(side="left", padx=4, pady=6)
        self.btn_3v3 = ttk.Button(btns, text="开始 3v3", command=lambda: self.on_start(1),
                                  state="disabled")
        self.btn_3v3.pack(side="left", padx=4)
        self.btn_6v6 = ttk.Button(btns, text="开始 6v6", command=lambda: self.on_start(2),
                                  state="disabled")
        self.btn_6v6.pack(side="left", padx=4)
        self.btn_reload = ttk.Button(btns, text="重载规则", command=self.on_reload)
        self.btn_reload.pack(side="left", padx=4)
        self.btn_store = ttk.Button(btns, text="方案商店", command=self.on_store)
        self.btn_store.pack(side="left", padx=4)
        self.btn_dash = ttk.Button(btns, text="管理后台", command=self.on_dashboard)
        self.btn_dash.pack(side="left", padx=4)
        self.btn_stop = ttk.Button(btns, text="停止（打完本局）", command=self.on_stop,
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=4)

        self.panel = tk.Frame(root, bg="#101820", height=150)
        self.panel.pack(fill="x", padx=10, pady=(0, 4))
        self.panel.pack_propagate(False)
        self.lbl_round = tk.Label(self.panel, text="等待对战…", bg="#101820",
                                  fg="#9fd0ff", font=("Microsoft YaHei", 10))
        self.lbl_round.pack(pady=2)

        body = tk.Frame(self.panel, bg="#101820")
        body.pack()
        self.img_my = tk.Label(body, bg="#101820")
        self.img_my.grid(row=0, column=0, padx=6)
        self.lbl_my = tk.Label(body, text="我方", bg="#101820", fg="#e8f4ff",
                               font=("Microsoft YaHei", 9), justify="center")
        self.lbl_my.grid(row=1, column=0, padx=6)
        vs = tk.Label(body, text="VS", bg="#101820", fg="#ff9f43",
                      font=("Microsoft YaHei", 12, "bold"))
        vs.grid(row=0, column=1, rowspan=2, padx=18)
        self.img_opp = tk.Label(body, bg="#101820")
        self.img_opp.grid(row=0, column=2, padx=6)
        self.lbl_opp = tk.Label(body, text="对手", bg="#101820", fg="#ffe8e8",
                                font=("Microsoft YaHei", 9), justify="center")
        self.lbl_opp.grid(row=1, column=2, padx=6)

        self.frame_multi = ttk.LabelFrame(root, text="多开（多账号）", padding=6)
        self.frame_multi.pack(fill="x", padx=10, pady=(0, 4))
        mrow = ttk.Frame(self.frame_multi)
        mrow.pack(fill="x")
        self.btn_multi_start = ttk.Button(mrow, text="多开启动", command=self.on_multi_start)
        self.btn_multi_start.pack(side="left", padx=4)
        self.btn_multi_stop = ttk.Button(mrow, text="多开停止", command=self.on_multi_stop,
                                         state="disabled")
        self.btn_multi_stop.pack(side="left", padx=4)
        self.btn_add_account = ttk.Button(mrow, text="加号向导",
                                          command=self.on_add_account)
        self.btn_add_account.pack(side="left", padx=4)
        self.lbl_multi = ttk.Label(mrow, text="账号：—")
        self.lbl_multi.pack(side="left", padx=10)

        self.lbl = ttk.Label(root, text="状态：空闲", padding=(10, 2))
        self.lbl.pack(fill="x")
        self.lbl_stats = ttk.Label(root, text="战绩：—", padding=(10, 0))
        self.lbl_stats.pack(fill="x")
        self.txt = scrolledtext.ScrolledText(root, height=20, state="disabled")
        self.txt.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    # ---------------------------------------------------------------- 日志
    LOG_FILE = r"C:\pktcap\peak_gui.log"
    PET_IMG = r"E:\seer研究室\seer_cfg\image\pet"

    def _avatar(self, pid, size=72):
        """加载精灵头像（缓存）。"""
        if not hasattr(self, "_imgs"):
            self._imgs = {}
        if pid in self._imgs:
            return self._imgs[pid]
        try:
            from PIL import Image, ImageTk
            path = os.path.join(self.PET_IMG, "%d.png" % int(pid))
            if not os.path.exists(path):
                self._imgs[pid] = None
                return None
            im = Image.open(path).convert("RGBA")
            im.thumbnail((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            self._imgs[pid] = ph
            return ph
        except Exception:                                # noqa: BLE001
            self._imgs[pid] = None
            return None

    def refresh_battle(self):
        """定时刷新对战面板。"""
        try:
            r = getattr(self.runner, "last_round", None) if self.runner else None
            if r:
                my, opp = r.get("my") or {}, r.get("opp") or {}
                self.lbl_round.configure(text="第 %d 回合" % r.get("round", 0))
                im = self._avatar(my.get("pid"))
                if im:
                    self.img_my.configure(image=im)
                    self.img_my.image = im
                self.lbl_my.configure(text="%s\nHP %s/%s\n%s"
                                      % (my.get("name", "?"), my.get("hp", 0),
                                         my.get("maxhp", 0), my.get("skill", "")))
                im = self._avatar(opp.get("pid"))
                if im:
                    self.img_opp.configure(image=im)
                    self.img_opp.image = im
                self.lbl_opp.configure(text="%s\nHP %s/%s\n%s"
                                       % (opp.get("name", "?"), opp.get("hp", 0),
                                          opp.get("maxhp", 0), opp.get("skill", "")))
        except Exception:                                # noqa: BLE001
            pass
        try:
            if self.runner:
                w, l, d, rate = self.runner.win_rate()
                self.lbl_stats.configure(
                    text="战绩：%d 胜 %d 负 %d 平   胜率 %.1f%%" % (w, l, d, rate))
        except Exception:                                # noqa: BLE001
            pass
        try:
            if self.multi:
                st = self.multi.stats()
                txt = "  ".join("#%d %d胜%d负 %.0f%%"
                                % (x["account"], x["wins"], x["losses"], x["rate"])
                                for x in st) or "—"
                self.lbl_multi.configure(text="账号：" + txt)
        except Exception:                                # noqa: BLE001
            pass
        self.root.after(400, self.refresh_battle)

    def log(self, msg):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
        try:
            with open(self.LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

        def _do():
            self.txt.configure(state="normal")
            self.txt.insert("end", line + "\n")
            self.txt.see("end")
            self.txt.configure(state="disabled")
        try:
            self.root.after(0, _do)
        except Exception:                                # noqa: BLE001
            pass

    def set_status(self, s):
        try:
            self.root.after(0, lambda: self.lbl.configure(text="状态：" + s))
        except Exception:                                # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 登录
    def on_login(self):
        self.btn_login.configure(state="disabled")
        threading.Thread(target=self._login_flow, daemon=True).start()

    def _login_flow(self):
        cfg = {}
        try:
            cfg = load_cfg()
        except Exception:                                # noqa: BLE001
            cfg = {"uid": self.ent_uid.get().strip(), "duid": "",
                   "appid": "20210906002", "refresh_token": ""}

        # 1) 先试 refresh_token
        if cfg.get("refresh_token"):
            self.set_status("尝试用已保存凭据登录")
            tok, err = refresh_token(cfg)
            if tok:
                self.log("refresh_token 有效，已换 token: %s…" % tok[:8])
                self._enable_start("账号已就绪")
                return
            self.log("refresh_token 失效: %s" % err)

        # 2) 首次登录：开 MITM + 启动登录器，等你自己登录一次
        self.log("开始首次登录流程：启动 MITM 代理…")
        self.set_status("等待你在登录器里登录")
        if not self._start_mitm():
            self.log("MITM 启动失败（需要管理员/端口占用）")
            self.root.after(0, lambda: self.btn_login.configure(state="normal"))
            return
        set_proxy(True)
        self.log("系统代理已指向 127.0.0.1:8899")
        ts = time.time()
        uid = self.ent_uid.get().strip() or cfg.get("uid", "")
        if os.path.exists(LAUNCHER):
            try:
                subprocess.Popen([LAUNCHER])
                self.log("已启动登录器，请在里面输入账号密码登录（只需这次）")
            except Exception as e:                       # noqa: BLE001
                self.log("启动登录器失败: %s" % e)
        got = self._wait_token(ts, uid, timeout=420)
        set_proxy(False)
        if got:
            self.log("已抓到登录凭据并保存（以后不用再登录）")
            self._enable_start("账号已就绪")
        else:
            self.log("超时：没抓到登录凭据")
            self.root.after(0, lambda: self.btn_login.configure(state="normal"))

    def _start_mitm(self):
        if self.mitm_proc and self.mitm_proc.poll() is None:
            return True
        try:
            self.mitm_proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", MITM_SCRIPT, "-Port", "8899"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:                                # noqa: BLE001
            return False
        for _ in range(30):
            try:
                with socket.create_connection(("127.0.0.1", 8899), timeout=0.5):
                    return True
            except OSError:
                time.sleep(0.5)
        return False

    def _wait_token(self, since, uid, timeout=420, save_path=None):
        """等 MITM 抓到新 token，保存 refresh_token。"""
        end = time.time() + timeout
        seen = set()
        while time.time() < end:
            for f in os.listdir(BODY_DIR) if os.path.isdir(BODY_DIR) else []:
                if "account-co" not in f or not f.endswith(".bin"):
                    continue
                path = os.path.join(BODY_DIR, f)
                if path in seen:
                    continue
                seen.add(path)
                try:
                    data = open(path, "rb").read()
                except OSError:
                    continue
                i = data.find(b"{")
                if i < 0:
                    continue
                try:
                    obj, _ = json.JSONDecoder().raw_decode(
                        data[i:].decode("utf-8", "ignore"))
                except Exception:                        # noqa: BLE001
                    continue
                d = (obj.get("data") or {}) if isinstance(obj, dict) else {}
                tok = d.get("token")
                rt = d.get("refresh_token")
                if tok and rt and re.fullmatch(r"[0-9a-f]{32}", tok):
                    cfg = {"uid": str(d.get("uid") or uid), "refresh_token": rt,
                           "duid": self._guess_duid(), "appid": "20210906002",
                           "updated": time.strftime("%Y-%m-%dT%H:%M")}
                    if save_path:
                        os.makedirs(os.path.dirname(save_path), exist_ok=True)
                        with open(save_path, "w", encoding="utf-8") as fh:
                            json.dump(cfg, fh, ensure_ascii=False, indent=2)
                        self.log("已保存凭据 uid=%s → %s"
                                 % (cfg["uid"], os.path.basename(save_path)))
                    else:
                        save_cfg(cfg)
                        self.log("已保存凭据 uid=%s" % cfg["uid"])
                    return True
            time.sleep(0.5)
        return False

    def _guess_duid(self):
        try:
            cfg = load_cfg()
            if cfg.get("duid"):
                return cfg["duid"]
        except Exception:                                # noqa: BLE001
            pass
        return "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk"

    def _enable_start(self, status):
        self.set_status(status)
        def _do():
            self.btn_login.configure(state="normal")
            self.btn_3v3.configure(state="normal")
            self.btn_6v6.configure(state="normal")
        self.root.after(0, _do)

    # ---------------------------------------------------------------- 巅峰
    def on_start(self, mode=1):
        if self.runner and self.runner.running:
            return
        from peak_runner import PeakRunner
        self.runner = PeakRunner(log=self.log, mode=mode)
        self.runner.start()
        self.set_status("3v3 巅峰中" if mode == 1 else "6v6 巅峰中")
        self.btn_3v3.configure(state="disabled")
        self.btn_6v6.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while self.runner and self.runner.running:
            time.sleep(1)
        self.set_status("已停止")
        def _do():
            self.btn_3v3.configure(state="normal")
            self.btn_6v6.configure(state="normal")
            self.btn_stop.configure(state="disabled")
        self.root.after(0, _do)

    def on_add_account(self):
        """加号向导：开 MITM → 提示用新账号登录 → 抓 refresh_token → 存盘。"""
        self.btn_add_account.configure(state="disabled")
        threading.Thread(target=self._add_account_flow, daemon=True).start()

    def _add_account_flow(self):
        try:
            # 找下一个可用编号
            n = 2
            while os.path.exists(os.path.join(
                    r"E:\seer研究室\客户端协议分析-2026-11-15\capture",
                    "seer_auth_%d.json" % n)):
                n += 1
            out_path = os.path.join(r"E:\seer研究室\客户端协议分析-2026-11-15\capture",
                                    "seer_auth_%d.json" % n)
            self.log("=== 加号向导：准备添加第 %d 个账号 ===" % n)
            if not self._start_mitm():
                self.log("MITM 启动失败")
                return
            set_proxy(True)
            ts = time.time()
            # 清空旧抓包，便于识别新 token
            try:
                for f in os.listdir(BODY_DIR):
                    if "account-co" in f:
                        os.remove(os.path.join(BODY_DIR, f))
            except Exception:                            # noqa: BLE001
                pass
            self.log("代理已开启，请用【新账号】打开登录器登录（只需一次）")
            ok = self._wait_token(ts, "", timeout=420, save_path=out_path)
            set_proxy(False)
            if ok:
                self.log("=== 加号完成：%s ===" % os.path.basename(out_path))
            else:
                self.log("=== 加号超时/失败，已关闭代理 ===")
        except Exception as e:                            # noqa: BLE001
            self.log("加号向导异常: %s" % e)
            try:
                set_proxy(False)
            except Exception:                             # noqa: BLE001
                pass
        finally:
            try:
                self.root.after(0, lambda: self.btn_add_account.configure(state="normal"))
            except Exception:                             # noqa: BLE001
                pass

    def on_multi_start(self):
        try:
            from multi_runner import MultiManager, find_auths
            auths = find_auths()
            if not auths:
                self.log("没有找到多开凭据（capture/seer_auth_2.json）")
                return
            mode = 2
            self.multi = MultiManager(mode=mode, log=self.log)
            n = self.multi.start()
            self.log("多开启动：%d 个账号" % n)
            self.btn_multi_start.configure(state="disabled")
            self.btn_multi_stop.configure(state="normal")
        except Exception as e:                            # noqa: BLE001
            self.log("多开启动失败: %s" % e)

    def on_multi_stop(self):
        if self.multi:
            self.multi.stop()
            self.log("多开已停止")
        self.btn_multi_start.configure(state="normal")
        self.btn_multi_stop.configure(state="disabled")

    def _auto_update_check(self, first=True):
        """后台检查商店更新（不阻塞界面）。"""
        import threading

        def work():
            try:
                import script_store as st
                upd, new = st.check_updates(log=lambda m: None)
                n = len(upd) + len(new)
                if upd:
                    self.log("发现 %d 个方案可更新" % len(upd))
                if new:
                    self.log("发现 %d 个新方案可安装" % len(new))
                try:
                    txt = "方案商店" + (" (%d)" % n if n else "")
                    self.root.after(0, lambda: self.btn_store.configure(text=txt))
                except Exception:                        # noqa: BLE001
                    pass
            except Exception:                            # noqa: BLE001
                pass
            finally:
                # 每 6 小时再查一次
                try:
                    self.root.after(6 * 3600 * 1000,
                                    lambda: self._auto_update_check(False))
                except Exception:                        # noqa: BLE001
                    pass

        threading.Thread(target=work, daemon=True).start()

    def on_store(self):
        """方案商店：列出目录中的脚本包，支持安装/更新。"""
        import threading
        import tkinter.messagebox as mb
        win = tk.Toplevel(self.root)
        win.title("方案商店")
        win.geometry("640x420")
        cols = ("名称", "作者", "版本", "已装", "状态")
        tv = ttk.Treeview(win, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (240, 100, 70, 70, 110)):
            tv.heading(c, text=c)
            tv.column(c, width=w, anchor="w")
        tv.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=(0, 8))
        status = ttk.Label(bar, text="读取目录…")
        status.pack(side="left")

        def refresh():
            for i in tv.get_children():
                tv.delete(i)
            try:
                import script_store as st
                cat = st.load_catalog()
                if cat.get("error"):
                    status.configure(text="目录读取失败: " + cat["error"])
                    return
                local = st.installed_versions()
                upd, new = st.check_updates(log=self.log)
                upd_names = {p["name"] for p in upd}
                new_names = {p["name"] for p in new}
                for p in cat.get("packages") or []:
                    name = p.get("name", "")
                    st_txt = ("可更新" if name in upd_names else
                              ("未安装" if name in new_names else "已安装"))
                    tv.insert("", "end", values=(name, p.get("author", ""),
                                                 p.get("version", ""),
                                                 local.get(name, "-"), st_txt))
                status.configure(text="共 %d 个方案，可更新 %d 个，未安装 %d 个"
                                      % (len(cat.get("packages") or []), len(upd), len(new)))
            except Exception as e:                        # noqa: BLE001
                status.configure(text="异常: %s" % e)

        def do_install():
            sel = tv.selection()
            if not sel:
                status.configure(text="请先选中一个方案")
                return
            name = tv.item(sel[0], "values")[0]
            import script_store as st
            cat = st.load_catalog()
            pkg = next((p for p in (cat.get("packages") or [])
                        if p.get("name") == name), None)
            if not pkg:
                status.configure(text="目录里找不到该方案")
                return

            def work():
                status.configure(text="安装中: " + name)
                ok, msg = st.install(pkg, log=self.log)
                status.configure(text=("安装成功: " if ok else "安装失败: ") + msg)
                self.root.after(0, refresh)
            threading.Thread(target=work, daemon=True).start()

        ttk.Button(bar, text="刷新目录", command=refresh).pack(side="right", padx=4)
        ttk.Button(bar, text="安装 / 更新", command=do_install).pack(side="right", padx=4)
        refresh()

    def on_dashboard(self):
        """启动本地管理后台并打开浏览器。"""
        import subprocess
        import webbrowser
        url = "http://127.0.0.1:8765"
        if not getattr(self, "_dash", None):
            try:
                script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "dashboard.py")
                self._dash = subprocess.Popen(
                    [sys.executable, script, "--port", "8765"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.log("管理后台已启动: %s" % url)
            except Exception as e:                        # noqa: BLE001
                self.log("后台启动失败: %s" % e)
                return
        try:
            webbrowser.open(url)
        except Exception:                                # noqa: BLE001
            pass

    def on_reload(self):
        if self.runner and self.runner.running:
            self.runner.reload_rules(self.cmb_pkg.get())
        else:
            self.log("当前未在对战中，直接重启工具即可")

    def on_stop(self):
        if self.runner:
            self.runner.stop()
            self.set_status("本局结束后停止" if self.runner.in_battle else "已停止")
        self.log("用户点击停止")


def main():
    root = tk.Tk()
    app = App(root)
    root.after(500, app.refresh_battle)
    root.after(3000, app._auto_update_check)
    root.mainloop()


if __name__ == "__main__":
    main()
