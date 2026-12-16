# -*- coding: utf-8 -*-
"""打包前准备：收集运行所需数据/图标，生成 package_data/ 与 app.ico。

输出：
  work/package_data/seer_cfg/json/*.ini     (策略数据 4 个)
  work/package_data/seer_cfg/image/pet/*.png (头像)
  work/package_data/assets/*.json            (replay/预热/自检帧)
  work/app.ico                               (应用图标)
"""
import os
import shutil
import sys

WORK = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORK)
import client_paths as CP  # noqa: E402

PKG = os.path.join(WORK, "package_data")
JSON_FILES = ("skillTypes.ini", "typesRelation.ini", "moves.ini", "Monsters2.ini",
              "skill_effect.ini", "petEffectIcons.ini", "effectIcon.ini",
              "battle_effects.ini", "SignBuff.ini", "AllSkin.ini")
SCRIPT_PKG_SRC = r"E:\seer研究室\seer_cfg\Peak\重聚转换"
SCRIPT_PACKAGES = ("实验室当前阵容V66", "实验室终版V52", "实验室V74-帝录留场")
SOUL_INDEX_CANDIDATES = (
    r"E:\seer研究室\seer_cfg\json\soul_index.json",
    r"E:\seer研究室\全部脚本与对战记录\seer实验室\output\PVP强度表V3_20261018\剩余534魂印条款索引.json",
)
ASSET_FILES = ("replay_template.json", "peak_preheat.json", "battle_3v3_frames.json",
               "world_load_template.json", "logo.png")


def copy_json():
    dst = os.path.join(PKG, "seer_cfg", "json")
    os.makedirs(dst, exist_ok=True)
    for name in JSON_FILES:
        src = os.path.join(CP.SEER_JSON, name)
        if not os.path.isfile(src):
            print("缺少数据文件:", src)
            return False
        shutil.copy2(src, os.path.join(dst, name))
        print("  json:", name, "%.1f MB" % (os.path.getsize(src) / 1048576))
    for cand in SOUL_INDEX_CANDIDATES:
        if os.path.isfile(cand):
            shutil.copy2(cand, os.path.join(dst, "soul_index.json"))
            print("  json: soul_index.json",
                  "%.1f MB" % (os.path.getsize(cand) / 1048576))
            break
    return True


def copy_images():
    src_dir = CP.PET_IMG
    dst = os.path.join(PKG, "seer_cfg", "image", "pet")
    os.makedirs(dst, exist_ok=True)
    n = 0
    total = 0
    for fn in os.listdir(src_dir):
        if not fn.lower().endswith(".png"):
            continue
        src = os.path.join(src_dir, fn)
        try:
            shutil.copy2(src, os.path.join(dst, fn))
            n += 1
            total += os.path.getsize(src)
        except OSError:
            continue
    print("  头像:", n, "张 %.1f MB" % (total / 1048576))
    return n > 0


def copy_assets():
    dst = os.path.join(PKG, "assets")
    os.makedirs(dst, exist_ok=True)
    for name in ASSET_FILES:
        src = os.path.join(WORK, name)
        if not os.path.isfile(src):
            print("缺少资源:", src)
            return False
        shutil.copy2(src, os.path.join(dst, name))
        print("  asset:", name, os.path.getsize(src))
    return True


def copy_scripts():
    """复制内置脚本方案（重聚风格 5 表脚本包）。"""
    dst_root = os.path.join(PKG, "seer_cfg", "Peak")
    os.makedirs(dst_root, exist_ok=True)
    n = 0
    for name in SCRIPT_PACKAGES:
        src = os.path.join(SCRIPT_PKG_SRC, name)
        if not os.path.isdir(src):
            print("缺少脚本方案:", src)
            continue
        shutil.copytree(src, os.path.join(dst_root, name))
        n += 1
    print("  脚本方案:", n, "个")
    return n > 0


def make_icon():
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        print("PIL 不可用，跳过图标")
        return False
    src = None
    _logo = os.path.join(WORK, "logo.png")
    if os.path.isfile(_logo):
        src = _logo
    if not src:
        d = os.path.join(PKG, "seer_cfg", "image", "pet")
        if os.path.isdir(d):
            names = sorted(os.listdir(d))
            if names:
                src = os.path.join(d, names[0])
    if not src:
        return False
    try:
        im = Image.open(src).convert("RGBA")
        im = im.resize((256, 256), Image.LANCZOS)
        im.save(os.path.join(WORK, "app.ico"),
                sizes=[(256, 256), (128, 128), (64, 64), (48, 48),
                       (32, 32), (24, 24), (16, 16)])
        print("  图标: app.ico（来源 %s）" % os.path.basename(src))
        return True
    except Exception as e:  # noqa: BLE001
        print("图标生成失败:", e)
        return False


def main():
    if os.path.isdir(PKG):
        shutil.rmtree(PKG)
    os.makedirs(PKG)
    ok = copy_json() and copy_images() and copy_assets() and copy_scripts()
    make_icon()
    if not ok:
        print("数据收集失败")
        return 1
    total = sum(os.path.getsize(os.path.join(r, f))
                for r, _d, fs in os.walk(PKG) for f in fs)
    print("package_data 总大小: %.1f MB" % (total / 1048576))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
