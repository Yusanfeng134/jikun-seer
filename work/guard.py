# -*- coding: utf-8 -*-
"""客户端保护模块：反调试 / 文件完整性校验 / 字符串解码。

- check_startup(): 启动时调用；返回 (ok, reason)。
  检测到调试器或关键文件被篡改时返回 False，由调用方退出。
- 兼容开发环境：未打包时默认跳过完整性校验；可用 FLASH_NO_GUARD=1 完全关闭。
"""
import ctypes
import hashlib
import json
import os
import sys

_XOR = 0x5A

# 高置信度调试器窗口关键字（不再使用裸 "ida"，避免误伤 AIDA64）
_DEBUGGER_TITLES = ("x64dbg", "x32dbg", "ollydbg", "windbg",
                    "cheat engine", "cheatengine", "process hacker",
                    "ghidra", "dnspy", "scylla",
                    "ida pro", "ida64", "ida:", "idag", "idat")


def decode_str(s):
    """解码 client_paths 里的 XOR+base64 字符串。"""
    import base64
    try:
        raw = base64.b64decode(str(s).encode())
        return bytes(b ^ _XOR for b in raw).decode("utf-8")
    except Exception:                  # noqa: BLE001
        return ""


def _attached_debugger():
    """只有真实调试器附加当前进程时才返回 True（IsDebuggerPresent）。"""
    try:
        return bool(ctypes.windll.kernel32.IsDebuggerPresent())
    except Exception:                  # noqa: BLE001
        return False


def _debugger_windows():
    """扫描常见调试器窗口标题（仅作提示/严格模式用，默认不阻止）。"""
    try:
        u32 = ctypes.windll.user32
        hit = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _cb(hwnd, _lp):
            n = u32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(hwnd, buf, n + 1)
                t = (buf.value or "").lower()
                for kw in _DEBUGGER_TITLES:
                    if kw in t:
                        hit.append(buf.value)
                        return True
            return True

        u32.EnumWindows(_cb, 0)
        return hit
    except Exception:                  # noqa: BLE001
        return []


def _base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def check_integrity():
    base = _base_dir()
    mf = os.path.join(base, "integrity.json")
    if not os.path.isfile(mf):
        return True, "no-manifest"
    try:
        with open(mf, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                  # noqa: BLE001
        return False, "manifest-bad"
    files = data.get("files") or {}
    if not files:
        return False, "manifest-empty"
    for rel, expect in files.items():
        fp = os.path.join(base, rel.replace("/", os.sep))
        try:
            h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        except OSError:
            return False, "missing:" + rel
        if h.upper() != str(expect).upper():
            return False, "modified:" + rel
    return True, "ok"


def _guard_off_file():
    try:
        base = _base_dir()
        for fn in ("guard_off.txt", os.path.join("userdata", "guard_off.txt")):
            if os.path.isfile(os.path.join(base, fn)):
                return True
    except Exception:                  # noqa: BLE001
        pass
    return False


def check_startup():
    if os.environ.get("FLASH_NO_GUARD") == "1":
        return True, "disabled"
    if _guard_off_file():
        return True, "disabled-by-file"
    # 硬检测：真实调试器附加 → 退出
    if _attached_debugger():
        return False, "debugger"
    # 软检测：发现调试器窗口 → 默认只记录不阻止（避免 AIDA64/安全软件误报）
    _win = _debugger_windows()
    _strict = os.environ.get("FLASH_GUARD_STRICT") == "1"
    if _win and _strict:
        return False, "debugger-window"
    if _win:
        try:
            _log_guard("检测到调试器窗口（已忽略，防止误报）：%s"
                       % (",".join(_win[:3])))
        except Exception:              # noqa: BLE001
            pass
    if getattr(sys, "frozen", False) or os.environ.get("FLASH_FORCE_GUARD") == "1":
        return check_integrity()
    return True, "dev"


def _log_guard(msg):
    try:
        import time as _t
        base = _base_dir()
        work = os.path.join(base, "userdata")
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, "guard.log"), "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (_t.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:                  # noqa: BLE001
        pass


def fail_message(reason):
    text = ("运行环境校验失败（%s）。\n\n"
            "如为安全软件/调试工具误报，请先关闭它们再重试（常见：AIDA64、"
            "Cheat Engine、Process Hacker、x64dbg 等）；或重新解压完整客户端。" % reason)
    try:
        if len(sys.argv) >= 2 and sys.argv[1] == "--mode":
            print("GUARD_FAIL:", reason)
            return
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("鸡坤PVP助手", text)
        r.destroy()
    except Exception:                  # noqa: BLE001
        pass
