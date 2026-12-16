"""方案商店：从目录（HTTP 或本地路径）下载 / 更新脚本包。

目录格式（store.json）：
{
  "version": 1,
  "packages": [
    {"name":"实验室均衡阵容V67","author":"实验室","version":"67",
     "desc":"均衡阵容","url":"file:///E:/.../V67.zip",
     "sha256":"...","updated":"2026-11-18"}
  ]
}
"""

from __future__ import annotations
import paths  # noqa: E402

import hashlib
import io
import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

PEAK_ROOT = paths.PEAK_ROOT
STORE_URL = os.path.join(PEAK_ROOT, "store.json")     # 默认本地目录；可换成 http 地址
TMP = os.path.join(paths.TMP)


def load_catalog(url=STORE_URL):
    """读取商店目录（支持 http(s) / file:// / 本地路径）。"""
    try:
        if url.startswith(("http://", "https://")):
            with urllib.request.urlopen(url, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))
        path = url[8:] if url.startswith("file:///") else url
        path = path.replace("/", os.sep)
        if path.startswith(os.sep) and len(path) > 2 and path[2] == ":":
            path = path[1:]
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as e:                            # noqa: BLE001
        return {"error": str(e), "packages": []}


def installed_versions():
    """-> {方案名: 版本}（读 meta.ini）"""
    out = {}
    if not os.path.isdir(PEAK_ROOT):
        return out
    for d in os.listdir(PEAK_ROOT):
        p = os.path.join(PEAK_ROOT, d)
        if not os.path.isdir(p):
            continue
        ver = ""
        meta = os.path.join(p, "meta.ini")
        if os.path.exists(meta):
            try:
                txt = open(meta, encoding="gbk", errors="replace").read()
                m = re.search(r"^\s*version\s*=\s*(.+)$", txt, re.M)
                if m:
                    ver = m.group(1).split(";")[0].strip()
            except OSError:
                pass
        out[d] = ver
    return out


def _fetch(url, dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if url.startswith(("http://", "https://")):
        with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as fh:
            shutil.copyfileobj(r, fh)
    else:
        path = url[8:] if url.startswith("file:///") else url
        path = path.replace("/", os.sep)
        if path.startswith(os.sep) and len(path) > 2 and path[2] == ":":
            path = path[1:]
        shutil.copyfile(path, dest)
    return dest


def install(pkg, log=print, validate=True):
    """下载并安装一个包。返回 (ok, msg)。"""
    name = pkg.get("name") or ""
    url = pkg.get("url") or ""
    if not name or not url:
        return False, "目录项缺少 name/url"
    os.makedirs(TMP, exist_ok=True)
    zpath = os.path.join(TMP, "%s.zip" % re.sub(r"[^\w\-]+", "_", name))
    try:
        log("下载 %s …" % name)
        _fetch(url, zpath)
    except Exception as e:                            # noqa: BLE001
        return False, "下载失败: %s" % e
    # 校验 sha256
    want = (pkg.get("sha256") or "").lower()
    if want:
        h = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
        if h != want:
            return False, "校验失败（sha256 不匹配）"
    # 解压到临时目录
    extract = os.path.join(TMP, "x_" + re.sub(r"[^\w\-]+", "_", name))
    shutil.rmtree(extract, ignore_errors=True)
    os.makedirs(extract, exist_ok=True)
    try:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(extract)
    except Exception as e:                            # noqa: BLE001
        return False, "解压失败: %s" % e
    # 找到包根目录（含 精灵出招/ 的那一层）
    src = extract
    if not os.path.isdir(os.path.join(src, "精灵出招")):
        for d in os.listdir(extract):
            cand = os.path.join(extract, d)
            if os.path.isdir(os.path.join(cand, "精灵出招")):
                src = cand
                break
        else:
            return False, "包里没有 精灵出招/ 目录"
    # 可选：调用校验器
    if validate:
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "report"))
            from script_lint import lint_package
            rep = lint_package(src)
            if rep.get("errors"):
                return False, "校验失败: %s" % "; ".join(rep["errors"])
        except Exception:                            # noqa: BLE001
            pass
    dest = os.path.join(PEAK_ROOT, name)
    try:
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
    except Exception as e:                            # noqa: BLE001
        return False, "安装失败: %s" % e
    log("已安装: %s" % name)
    return True, "安装成功"


def check_updates(log=print):
    """对比目录与本地版本，返回 (可更新, 未安装)。"""
    cat = load_catalog()
    if cat.get("error"):
        log("商店目录读取失败: %s" % cat["error"])
        return [], []
    local = installed_versions()
    upd, new = [], []
    for p in cat.get("packages") or []:
        name = p.get("name")
        if not name:
            continue
        if name not in local:
            new.append(p)
        elif str(p.get("version", "")) and str(p.get("version")) != str(local.get(name, "")):
            upd.append(p)
    return upd, new
