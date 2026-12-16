# -*- coding: utf-8 -*-
"""一键打包客户端：PyInstaller onedir + 数据 + 图标，并生成 zip 分发包。"""
import os
import shutil
import subprocess
import sys
import time

WORK = os.path.dirname(os.path.abspath(__file__))
NAME = "SeerPeakClient"
import client_paths as _CPB  # noqa: E402
VERSION = _CPB.VERSION
DIST = os.environ.get("BUILD_DIST") or os.path.join(WORK, "dist")
BUILD = os.path.join(WORK, "build_tmp")


def run(cmd, **kw):
    print(">>", " ".join(str(c) for c in cmd)[:400], flush=True)
    return subprocess.run(cmd, cwd=WORK, **kw)


def _backup_userdata():
    """备份旧 dist 里的 userdata（登录凭据等），打包后恢复。"""
    import shutil
    src = os.path.join(DIST, NAME, "userdata")
    dst = os.path.join(WORK, "_userdata_backup")
    if os.path.isdir(src):
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        try:
            shutil.copytree(src, dst)
            print("[build] 已备份 userdata（登录凭据/统计）", flush=True)
        except OSError as e:
            print("[build] 备份 userdata 失败:", e, flush=True)


def _restore_userdata():
    import shutil
    src = os.path.join(WORK, "_userdata_backup")
    dst = os.path.join(DIST, NAME, "userdata")
    if os.path.isdir(src):
        try:
            if os.path.isdir(dst):
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
            print("[build] 已恢复 userdata", flush=True)
        except OSError as e:
            print("[build] 恢复 userdata 失败:", e, flush=True)


def _restore_pyd_sources():
    import glob as _glob
    for _bak in _glob.glob(os.path.join(WORK, "*.py.__pyd_bak")):
        try:
            os.replace(_bak, _bak[:-len(".__pyd_bak")])
        except OSError:
            pass


def main():
    import atexit
    atexit.register(_restore_pyd_sources)
    _backup_userdata()
    # 1) 准备数据
    r = run([sys.executable, "-X", "utf8", os.path.join(WORK, "prepare_package_data.py")])
    if r.returncode != 0:
        print("数据准备失败")
        return 1
    # 2) PyInstaller
    pkg_data = os.path.join(WORK, "package_data")
    gui_file = os.path.join(WORK, "FlashClientGUI.pyw")
    icon = os.path.join(WORK, "app.ico")
    # 2.1) GUI 作为模块参与编译（包里不再放明文 .pyw）
    gui_mod_dir = os.path.join(BUILD, "gui_mod")
    try:
        os.makedirs(gui_mod_dir, exist_ok=True)
        _gui_src = os.path.join(WORK, "FlashClientGUI.pyw")
        _gui_dst = os.path.join(gui_mod_dir, "FlashClientGUI.py")
        with open(_gui_src, encoding="utf-8") as _fi:
            _gui_code = _fi.read()
        with open(_gui_dst, "w", encoding="utf-8") as _fo:
            _fo.write(_gui_code)
        print("[build] GUI 模块已准备（FlashClientGUI.py）", flush=True)
    except Exception as _e:  # noqa: BLE001
        print("[build] GUI 模块准备失败:", repr(_e), flush=True)
    pyd_dir = os.environ.get("BUILD_PYD_DIR") or ""
    pyd_mods = []
    pyd_deps = []
    pyd_baks = {}
    if pyd_dir and os.path.isdir(pyd_dir):
        import glob as _glob
        import ast as _ast
        _pyd_files = _glob.glob(os.path.join(pyd_dir, "*.pyd"))
        _deps = set()
        for _fp in _pyd_files:
            _mod = os.path.basename(_fp).split(".")[0]
            _src = os.path.join(WORK, _mod + ".py")
            if not os.path.isfile(_src):
                continue
            try:
                _tree = _ast.parse(open(_src, encoding="utf-8").read())
                for _node in _ast.walk(_tree):
                    if isinstance(_node, _ast.Import):
                        for _a in _node.names:
                            _deps.add(_a.name.split(".")[0])
                    elif isinstance(_node, _ast.ImportFrom):
                        if _node.level == 0 and _node.module:
                            _deps.add(_node.module.split(".")[0])
            except Exception as _e:  # noqa: BLE001
                print("[build] 解析依赖失败:", _mod, repr(_e), flush=True)
            _bak = _src + ".__pyd_bak"
            try:
                os.replace(_src, _bak)
                pyd_baks[_src] = _bak
                pyd_mods.append(_mod)
            except OSError as _e:  # noqa: BLE001
                print("[build] 隐藏源码失败:", _mod, repr(_e), flush=True)
        payload = set(pyd_mods)
        try:
            std = set(getattr(sys, "stdlib_module_names", ()))
        except Exception:              # noqa: BLE001
            std = set()
        for _d in sorted(_deps):
            if not _d or _d in payload:
                continue
            if (_d in std or os.path.isfile(os.path.join(WORK, _d + ".py"))
                    or _d in ("seerproto", "telemetry", "battle_bot",
                              "pets_from_init", "position_sim",
                              "tmf_client", "flash_crypto")):
                pyd_deps.append(_d)
        print("[build] 使用 Nuitka 编译模块 %d 个: %s"
              % (len(pyd_mods), ",".join(sorted(pyd_mods))), flush=True)
        print("[build] 编译模块依赖 hidden-import %d 个: %s"
              % (len(pyd_deps), ",".join(pyd_deps)), flush=True)
    paths = os.pathsep.join([
            r"C:\pktcap", r"C:\pktcap\client",
            r"E:\seer研究室\客户端协议分析-2026-11-15\tools",
            (pyd_dir if pyd_mods else ""), WORK, gui_mod_dir])


    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--windowed", "--onedir", "--name", NAME,
           "--add-data", pkg_data + os.pathsep + "data",

           "--paths", paths,
           "--collect-submodules", "seerproto",
           "--hidden-import", "seerproto.battle_fsm",
           "--hidden-import", "seerproto.bags",
           "--hidden-import", "seerproto.battle",
           "--hidden-import", "telemetry",
           "--hidden-import", "battle_bot",
           "--hidden-import", "pets_from_init",
           "--hidden-import", "position_sim",
           "--hidden-import", "peak_scripts",
           "--hidden-import", "tmf_client",
           "--hidden-import", "flash_crypto",
           "--hidden-import", "token_import",
           "--hidden-import", "battle_policy",
           "--hidden-import", "FlashClientGUI",
           "--hidden-import", "guard",
           "--hidden-import", "invite_check",
           "--hidden-import", "promo",
           ] + sum([[ "--hidden-import", _m]
                  for _m in (pyd_mods + pyd_deps)], []) + [
    "--hidden-import", "battle_knowledge",
    "--hidden-import", "battle_review",
           "--hidden-import", "client_paths",
           "--hidden-import", "uuid",
           "--hidden-import", "pathlib",
           "--hidden-import", "tkinter",
           "--hidden-import", "tkinter.ttk",
           "--hidden-import", "tkinter.messagebox",
           "--hidden-import", "tkinter.scrolledtext",
           "--hidden-import", "tkinter.simpledialog",
           "--hidden-import", "tkinter.font",
           "--hidden-import", "PIL",
           "--hidden-import", "PIL.Image",
           "--hidden-import", "PIL.ImageTk",
           "--hidden-import", "updater",
           "--hidden-import", "log_uploader",
           "--hidden-import", "feedback_client",
           "--hidden-import", "speed_data",
           "--hidden-import", "skill_effects",
           "--hidden-import", "ui_theme",
           "--hidden-import", "onboarding",
           "--hidden-import", "risk_guard",
           "--hidden-import", "account_guard",
           "--hidden-import", "crash_guard",
           "--hidden-import", "risk_telemetry",
           "--hidden-import", "promo_stats",
           "--hidden-import", "env_check",
           "--distpath", DIST, "--workpath", BUILD, "--specpath", BUILD,
           os.path.join(WORK, "client_main.py")]
    if os.path.isfile(icon):
        cmd[cmd.index("--name"):cmd.index("--name")] = ["--icon", icon]
    r = run(cmd)
    if r.returncode != 0:
        print("PyInstaller 失败")
        return 2
    out_dir = os.path.join(DIST, NAME)
    exe = os.path.join(out_dir, NAME + ".exe")
    if not os.path.isfile(exe):
        print("未找到 exe:", exe)
        return 3
    # 2.4) 抓帧启动脚本（排查用）
    try:
        _dbg_cmd = os.path.join(out_dir, "抓帧启动.cmd")
        with open(_dbg_cmd, "w", encoding="gbk", newline="\r\n") as _fh:
            _fh.write("@echo off\r\n")
            _fh.write("chcp 65001 >nul\r\n")
            _fh.write('cd /d "%~dp0"\r\n')
            _fh.write("set FLASH_DUMP_BATTLE=1\r\n")
            _fh.write("set FLASH_DEBUG_BATTLE=1\r\n")
            _fh.write("set FLASH_BATTLE_EVENTS=1\r\n")
            _fh.write('start "" SeerPeakClient.exe\r\n')
        print("[build] 已生成 抓帧启动.cmd", flush=True)
    except Exception as _e:  # noqa: BLE001
        print("[build] 生成抓帧脚本失败:", repr(_e), flush=True)

    # 2.45) 生成完整性清单（selfcheck/启动时 guard 校验）
    try:
        import hashlib as _hl2
        import json as _json2
        _files = {}
        for _rel in ("SeerPeakClient.exe", "_internal/PYZ-00.pyz",
                     "_internal/base_library.zip",
                     "_internal/python312.dll"):
            _fp = os.path.join(out_dir, _rel.replace("/", os.sep))
            if os.path.isfile(_fp):
                _files[_rel] = _hl2.sha256(open(_fp, "rb").read()).hexdigest().upper()
        import glob as _hl_glob
        for _pfp in _hl_glob.glob(os.path.join(out_dir, "_internal", "*.pyd")):
            _rel = "_internal/" + os.path.basename(_pfp)
            _files[_rel] = _hl2.sha256(open(_pfp, "rb").read()).hexdigest().upper()
        _mf = {"version": VERSION, "files": _files,
               "built": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(os.path.join(out_dir, "integrity.json"), "w",
                  encoding="utf-8") as _mfh:
            _json2.dump(_mf, _mfh, ensure_ascii=False, indent=1)
        print("[build] integrity.json 已生成（%d 个文件）" % len(_files), flush=True)
    except Exception as _e:  # noqa: BLE001
        print("[build] integrity.json 生成失败:", repr(_e), flush=True)

    # 2.5) 打包后自检：关键模块必须全部可导入
    try:
        _r2 = subprocess.run([exe, "--mode", "selfcheck"], cwd=WORK,
                             capture_output=True, text=True, timeout=120)
        _out = ((_r2.stdout or "") + (_r2.stderr or "")).strip()
        print("[build] selfcheck rc=%s %s" % (_r2.returncode, _out[:120]),
              flush=True)
        if _r2.returncode != 0:
            print("[build] WARN 自检失败：分发包可能无法启动（缺模块）",
                  flush=True)
            return 4
    except Exception as _e:  # noqa: BLE001
        print("[build] selfcheck 异常:", repr(_e), flush=True)

    # 2.6) 自检会创建空 userdata 目录，打包前清掉（避免进包）
    try:
        _ud = os.path.join(out_dir, "userdata")
        if os.path.isdir(_ud):
            shutil.rmtree(_ud, ignore_errors=True)
            print("[build] 已清理 selfcheck 产生的 userdata", flush=True)
    except Exception as _e:  # noqa: BLE001
        print("[build] 清理 userdata 失败:", repr(_e), flush=True)

    # 3) 使用说明 + 版本（优先用 用户手册.md）
    _manual = os.path.join(WORK, "用户手册.md")
    _manual_text = ""
    if os.path.isfile(_manual):
        try:
            _manual_text = open(_manual, encoding="utf-8").read()
        except OSError:
            _manual_text = ""
    with open(os.path.join(out_dir, "使用说明.txt"), "w", encoding="utf-8") as fh:
        if _manual_text:
            fh.write(_manual_text.replace("{version}", VERSION)
                     .replace("{date}", time.strftime("%Y-%m-%d")))
        else:
            fh.write("赛尔号巅峰客户端 v%s\n\n"
                     "1. 双击 %s.exe 打开\n"
                     "2. 第一次使用：请先用官方启动器登录一次你的账号\n"
                     "3. 输入米米号 → 点「登录」→ 点「开始」\n"
                     % (VERSION, NAME))
    # 3.5) 包内构建信息（供发布前校验：版本/构建时间）
    try:
        import json as _pm_json
        import time as _pm_time
        _pm = {"version": VERSION,
               "built": _pm_time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(os.path.join(out_dir, "pack_meta.json"), "w",
                  encoding="utf-8") as _fh:
            _fh.write(_pm_json.dumps(_pm, ensure_ascii=False, indent=1))
    except Exception:
        pass
    # 4) 更新包（根目录结构，供 updater 直接解压到安装目录）
    import hashlib
    import json as _json
    import time as _time
    upd_base = os.path.join(DIST, "%s-v%s-update" % (NAME, VERSION))
    shutil.make_archive(upd_base, "zip", out_dir)
    upd_zip = upd_base + ".zip"
    with open(upd_zip, "rb") as fh:
        _h = hashlib.sha256(fh.read()).hexdigest()
    meta = {
        "version": VERSION,
        "zip": os.path.basename(upd_zip),
        "sha256": _h,
        "size": os.path.getsize(upd_zip),
        "notes": getattr(__import__("client_paths", fromlist=["x"]), "UPDATE_NOTES", ""),
        "date": _time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(os.path.join(DIST, "version.json"), "w", encoding="utf-8") as fh:
        _json.dump(meta, fh, ensure_ascii=False, indent=1)
    print("更新包: %s (%.1f MB), version.json 已生成" % (upd_zip, meta["size"] / 1048576),
          flush=True)

    # 5) 完整包 zip
    zip_base = os.path.join(DIST, "%s-v%s" % (NAME, VERSION))
    shutil.make_archive(zip_base, "zip", DIST, NAME)
    size = os.path.getsize(zip_base + ".zip") / 1048576
    print("打包完成: %s.zip (%.1f MB)" % (zip_base, size), flush=True)
    print("可运行: %s" % exe, flush=True)

    # 6) 发布说明（含最终 SHA256）
    import hashlib as _hl
    with open(zip_base + ".zip", "rb") as fh:
        _zip_sha = _hl.sha256(fh.read()).hexdigest()
    with open(os.path.join(DIST, "发布说明.md"), "w", encoding="utf-8") as fh:
        fh.write("""# 鸡坤PVP助手 v%s 发布说明

## 一、运行要求
- Windows 10 / 11（64 位）
- 首次使用前，请先用**官方启动器（赛尔号PC登录器）**登录一次你的米米号（用于获取登录凭据）

## 二、安装与使用
1. 解压 SeerPeakClient-v%s.zip 到任意目录；
2. 双击 SeerPeakClient.exe；
3. 首次启动会弹出风险提示，阅读并同意后继续；
4. 账号框输入你的**米米号** → 点「登录」→ 成功后点「开始」；
5. 停止：点「请求停止」（当前局打完自动停止，保持登录）；再次开始无需重新登录；
6. 「工具与设置」页可调整参数、查看战报、编辑阵容、检查更新。

## 三、文件与校验
- 包大小：%.1f MB
- SHA256：%s
- 主程序：SeerPeakClient.exe（首次运行约需 5~10 秒解包）

## 四、风险与免责（务必阅读）
- 本工具是**第三方协议客户端，非官方软件**；
- 使用可能违反游戏用户协议，存在**账号被限制或封禁**的风险；
- 本工具**完全免费**，请勿从收费渠道获取；
- 不收集账号密码；登录凭据只保存在本机（DPAPI 加密）；
- 使用即视为你已知晓并自行承担上述风险。

## 五、常见问题
Q1：点登录提示「未找到登录缓存」？
    → 先用官方启动器登录一次该账号，再回来点「登录」。
Q2：Windows 提示「未知发布者」？
    → 免费第三方工具无代码签名，点「更多信息→仍要运行」。
Q3：点开始提示「请先登录」？
    → 先点「登录」成功（右上角显示在线）再点「开始」。
Q4：提示「账号在其它地方在线（顶号）」？
    → 关闭官方启动器/游戏窗口或其它设备同账号登录，等 1~2 分钟再试。
Q5：匹配不到人？
    → 巅峰有开放时段（以游戏内为准），不在时段会匹配超时。

## 六、自动更新（发布者用）
把以下两个文件上传到你的下载源（图床/Gitee Release/个人服务器）：
- SeerPeakClient-v%s-update.zip（更新包，根目录结构）
- ersion.json（版本信息，示例见下）

`json
%s`

用户启动客户端时会自动检查 ersion.json，发现新版本后提示更新；
也可在「工具与设置」手动点「检查更新」。
注意：ersion.json 里 zip 地址可以是相对路径（与 version.json 同目录）或完整 URL；
sha256 必须与更新包一致（客户端会校验）。
""" % (VERSION, VERSION, size, _zip_sha, VERSION,
        __import__("json").dumps(meta, ensure_ascii=False, indent=1)))
    print("发布说明.md 已更新", flush=True)
    _restore_userdata()
    return 0


if __name__ == "__main__":
    t0 = time.time()
    rc = main()
    print("耗时 %.0fs, rc=%d" % (time.time() - t0, rc), flush=True)
    raise SystemExit(rc)
