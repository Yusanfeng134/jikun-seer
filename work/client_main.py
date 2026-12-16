# -*- coding: utf-8 -*-
"""客户端启动入口（PyInstaller 打包入口）。

用法：
  SeerPeakClient.exe                 打开 GUI
  SeerPeakClient.exe --mode daemon   会话守护子进程（GUI 内部使用）
  SeerPeakClient.exe --mode report --date 2026-12-02
  SeerPeakClient.exe --mode bot 119049465 1 1 300
"""
import os
import sys


def _prepare_env():
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        if sys.stdout is not None:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr is not None:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    try:
        import client_paths as CP
        CP.ensure_dirs()
        os.environ.setdefault("SEER_TEL_DIR", os.path.join(CP.WORK, "telemetry"))
    except Exception:  # noqa: BLE001
        pass


def main():
    _prepare_env()
    try:
        import guard as _guard
        _ok, _why = _guard.check_startup()
        if not _ok:
            _guard.fail_message(_why)
            return 9
    except Exception:              # noqa: BLE001
        pass
    if len(sys.argv) >= 3 and sys.argv[1] == "--mode" and sys.argv[2] == "uploadlogs":
        try:
            import log_uploader
            ok = log_uploader.try_upload(int(os.environ.get("FLASH_UID", "0") or 0),
                                         {"reason": "manual"})
            print("UPLOAD_OK" if ok else "UPLOAD_SKIP_OR_FAIL")
            return 0 if ok else 1
        except Exception as e:  # noqa: BLE001
            print("UPLOAD_FAIL:", repr(e))
            return 2
    if len(sys.argv) >= 3 and sys.argv[1] == "--mode" and sys.argv[2] == "selfcheck":
        try:
            import flash_bot          # noqa: F401
            import seerproto.battle_fsm  # noqa: F401
            import seerproto.bags     # noqa: F401
            import session_daemon     # noqa: F401
            import battle_bot         # noqa: F401
            import pets_from_init     # noqa: F401
            import peak_scripts       # noqa: F401
            import updater            # noqa: F401
            print("SELFCHECK_OK")
            return 0
        except Exception as e:  # noqa: BLE001
            print("SELFCHECK_FAIL:", repr(e))
            return 1
    if len(sys.argv) >= 3 and sys.argv[1] == "--mode":
        mode = sys.argv[2]
        rest = sys.argv[3:]
        if mode == "daemon":
            # v1.6.8 启动崩溃熔断：缺模块/连续崩溃时不再无限重试
            try:
                import crash_guard as _CGD
                if _CGD.should_stop():
                    print("CRASH_GUARD: " + _CGD.message().replace("\n", " "))
                    return 9
            except Exception:      # noqa: BLE001
                pass
            import session_daemon
            return session_daemon.main()
        if mode == "review":
            import battle_review
            sys.argv = [sys.argv[0]] + rest
            return battle_review.main()
        if mode == "report":
            import daily_report
            sys.argv = [sys.argv[0]] + rest
            return daily_report.main()
        if mode == "bot":
            import flash_bot
            sys.argv = [sys.argv[0]] + rest
            return flash_bot.main()
        print("unknown mode:", mode)
        return 2
    import client_paths as CP
    if getattr(sys, "frozen", False):
        # 打包版：GUI 已作为模块编译进包，避免明文 .pyw 被直接读取
        import FlashClientGUI
        return FlashClientGUI.main() or 0
    import runpy
    if not os.path.isfile(CP.GUI_FILE):
        print("GUI 文件缺失:", CP.GUI_FILE)
        return 3
    try:
        runpy.run_path(CP.GUI_FILE, run_name="__main__")
    except SystemExit as e:  # noqa: BLE001
        return int(e.code or 0)
    return 0


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit:
        raise
    except BaseException:
        import traceback as _tb
        _text = _tb.format_exc()
        try:
            import crash_guard as _CG
            _fused = _CG.note_failure(_text)
        except Exception:      # noqa: BLE001
            _fused = False
        try:
            print("CRASH_GUARD: 客户端启动失败，已记录"
                  + ("；连续失败已熔断，请重新下载完整包" if _fused else ""))
            print(_text[-4000:])
        except Exception:      # noqa: BLE001
            pass
        raise SystemExit(9)
    raise SystemExit(_rc)
