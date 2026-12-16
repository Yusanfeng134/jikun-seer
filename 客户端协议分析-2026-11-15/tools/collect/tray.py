"""系统托盘 + 通知（pystray）。

- 最小化/关闭窗口 → 收进托盘
- 托盘菜单：显示主窗口 / 开始 3v3 / 开始 6v6 / 停止 / 打开后台 / 退出
- 通知：开打、胜负、掉线、禁赛预警等
"""

from __future__ import annotations

import os
import threading
import time

try:
    import pystray
    from PIL import Image
    _OK = True
except Exception:                                    # noqa: BLE001
    _OK = False

ICON_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "app.ico"),
    r"E:\seer研究室\客户端协议分析-2026-11-15\app.ico",
]


def _load_icon():
    for p in ICON_PATHS:
        p = os.path.normpath(p)
        try:
            if os.path.exists(p):
                return Image.open(p).resize((64, 64))
        except Exception:                            # noqa: BLE001
            continue
    img = Image.new("RGBA", (64, 64), (13, 20, 28, 255))
    return img


class Tray:
    def __init__(self, app, title="sanfeng巅峰助手"):
        self.app = app
        self.title = title
        self.icon = None
        self._last_notify = {}
        self._ready = _OK

    # ---------------------------------------------------------------- 生命周期
    def start(self):
        if not self._ready:
            return False
        try:
            menu = pystray.Menu(
                pystray.MenuItem("显示主窗口", lambda: self._ui(self.app.show_window),
                                 default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("开始 3v3", lambda: self._ui(lambda: self.app.on_start(1))),
                pystray.MenuItem("开始 6v6", lambda: self._ui(lambda: self.app.on_start(2))),
                pystray.MenuItem("停止（打完本局）", lambda: self._ui(self.app.on_stop)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("打开管理后台", lambda: self._ui(self.app.on_dashboard)),
                pystray.MenuItem("退出", self._quit),
            )
            self.icon = pystray.Icon("sanfeng", _load_icon(), self.title, menu)
            threading.Thread(target=self.icon.run, daemon=True).start()
            return True
        except Exception:                            # noqa: BLE001
            self._ready = False
            return False

    def _ui(self, fn):
        """托盘回调 → 主线程执行 Tk 操作。"""
        try:
            self.app.root.after(0, fn)
        except Exception:                            # noqa: BLE001
            pass

    def _quit(self):
        try:
            self.app.root.after(0, self.app.quit_app)
        except Exception:                            # noqa: BLE001
            pass
        self.stop()

    def stop(self):
        try:
            if self.icon:
                self.icon.stop()
        except Exception:                            # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 通知
    def notify(self, title: str, msg: str, throttle: float = 8.0):
        """发托盘通知（同类消息限流）。"""
        if not self._ready or not self.icon:
            return
        key = title
        now = time.time()
        if now - self._last_notify.get(key, 0) < throttle:
            return
        self._last_notify[key] = now
        try:
            self.icon.notify(msg, title)
        except Exception:                            # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 关键字映射
    EVENTS = [
        ("══ 对局结束：胜利", "胜利", 3.0),
        ("══ 对局结束：失败", "失败", 3.0),
        ("══ 对局结束：平局", "平局", 3.0),
        ("S2C 2504", "开始对局", 5.0),
        ("禁赛", "⚠ 禁赛预警", 10.0),
        ("处罚", "⚠ 处罚预警", 10.0),
        ("封号", "⚠ 封号预警", 10.0),
        ("连接断开", "掉线", 10.0),
        ("登录失败", "登录失败", 15.0),
        ("排队超时", "匹配超时，已重连", 20.0),
    ]

    def feed_log(self, line: str):
        """从日志行里识别事件并通知。"""
        for kw, title, throttle in self.EVENTS:
            if kw in line:
                self.notify(title, line[-80:], throttle)
                break
