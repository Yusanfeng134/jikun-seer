"""UI 布局：把界面元素坐标放在 JSON 里，代码只按名字点击。

为什么这样做：坐标是会变的东西（分辨率、窗口大小、游戏改版），
写死在代码里每次都要改代码；放 JSON 里可以标定一次、直接用，也方便我远程帮你填。

布局文件：capture\\ui_layout.json
{
  "window": {"fx": ..., "fy": ...},          # 可选：窗口比例基准（一般不需要）
  "skill_slots": [[0.2454,0.8766], ...],     # 技能1~4 + 第五技能
  "ban_slots":   [[fx,fy], ...],             # BP 禁选界面的精灵头像格（按显示顺序）
  "ban_confirm": [fx, fy],                   # BP 确认按钮
  "pick_slots":  [[fx,fy], ...],             # BP 选人界面格子（备用）
  "pick_confirm":[fx, fy],
  "match_button":[fx, fy],                   # 开始匹配按钮
  "ready_button":[fx, fy]                    # 准备/确定按钮（若有）
}

用法：
    from ui_layout import layout, click_element
    click_element("ban_confirm")
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

LAYOUT_PATH = os.path.join(os.path.dirname(_HERE), os.pardir, "capture", "ui_layout.json")

DEFAULTS = {
    # 已实测标定（游戏窗口 1622x956 窗口化）
    "skill_slots": [[0.2454, 0.8766], [0.4038, 0.8766],
                    [0.5622, 0.8766], [0.7225, 0.8766],
                    [0.0697, 0.8766]],
}


def layout() -> dict:
    data = dict(DEFAULTS)
    if os.path.exists(LAYOUT_PATH):
        try:
            raw = json.load(open(LAYOUT_PATH, encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)
        except Exception:                                # noqa: BLE001
            pass
    return data


def save(data: dict) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(LAYOUT_PATH)), exist_ok=True)
    with open(LAYOUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return LAYOUT_PATH


def get_point(name, index=None):
    """取元素坐标：name -> [fx,fy]；若 name 是列表则按 index 取。"""
    data = layout()
    val = data.get(name)
    if val is None:
        return None
    if isinstance(val, list) and val and isinstance(val[0], list):
        if index is None or not (0 <= index < len(val)):
            return None
        return tuple(val[index])
    if isinstance(val, list) and len(val) == 2 and all(isinstance(x, (int, float)) for x in val):
        return tuple(val)
    return None


def has(*names) -> bool:
    for n in names:
        if get_point(n) is None:
            return False
    return True


ALLOW_FOREGROUND_INPUT = False     # 是否允许降级到 SendInput（会抢鼠标）
IDLE_MIN = 0.35                     # 用户空闲至少多少秒才点（BP 连点设为 0）


def click_element(name, index=None):
    """按名字点击：优先"后台点击"（不动物理鼠标），必要时才降级。"""
    pt = get_point(name, index)
    if pt is None:
        return False, "布局里缺少坐标: %s%s" % (
            name, "" if index is None else "[%d]" % index)
    try:
        from ui_click import click_frac_restore
        return click_frac_restore(pt[0], pt[1], idle_min=IDLE_MIN)
    except Exception as e:                               # noqa: BLE001
        return False, "点击异常: %s" % e


if __name__ == "__main__":
    p = save(layout())
    print("布局文件:", os.path.abspath(p))
    for k, v in layout().items():
        print("  %-14s %s" % (k, v))
