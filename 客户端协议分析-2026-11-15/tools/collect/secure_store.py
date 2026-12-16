"""凭据加密存储（Windows DPAPI，无外部依赖）。

- 保存：DPAPI 加密后写 seer_auth.enc，并删除明文 seer_auth.json
- 读取：优先 .enc；若只有旧明文则读取后自动迁移
"""

from __future__ import annotations
import paths  # noqa: E402

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
DIR = paths.CAPTURE
PLAIN = os.path.join(DIR, "seer_auth.json")
ENC = os.path.join(DIR, "seer_auth.enc")

ENTROPY = b"sanfeng-peak-v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    inb, _b1 = _blob(data)
    ent, _b2 = _blob(ENTROPY)
    out = _Blob()
    ok = crypt32.CryptProtectData(ctypes.byref(inb), None, ctypes.byref(ent),
                                 None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("CryptProtectData 失败")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    inb, _b1 = _blob(data)
    ent, _b2 = _blob(ENTROPY)
    out = _Blob()
    ok = crypt32.CryptUnprotectData(ctypes.byref(inb), None, ctypes.byref(ent),
                                   None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("CryptUnprotectData 失败")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _backup(target: str):
    """覆盖前把旧文件备份为 .bak（凭据轮换失败可回滚）。"""
    try:
        if os.path.exists(target):
            import shutil
            shutil.copyfile(target, target + ".bak")
    except Exception:                                # noqa: BLE001
        pass


def save(cfg: dict, path: str = "") -> bool:
    """加密保存；同时删除明文。path 指定时（多账号）写 <path>.enc。"""
    try:
        os.makedirs(DIR, exist_ok=True)
        if path:
            target = path + ".enc"
        else:
            target = ENC
        _backup(target)
        blob = protect(json.dumps(cfg, ensure_ascii=False).encode("utf-8"))
        with open(target, "wb") as fh:
            fh.write(base64.b64encode(blob))
        if not path and os.path.exists(PLAIN):
            try:
                os.remove(PLAIN)
            except OSError:
                pass
        return True
    except Exception:                                # noqa: BLE001
        return False


def load(path: str = "") -> dict:
    """读取凭据：优先加密文件；兼容旧明文并自动迁移。"""
    enc = (path + ".enc") if path else ENC
    plain = path or PLAIN
    if os.path.exists(enc):
        try:
            raw = base64.b64decode(open(enc, "rb").read())
            return json.loads(unprotect(raw).decode("utf-8"))
        except Exception:                            # noqa: BLE001
            pass
    if os.path.exists(plain):
        try:
            cfg = json.load(open(plain, encoding="utf-8"))
        except Exception:                            # noqa: BLE001
            return {}
        if cfg and not path:
            save(cfg)                                # 自动迁移到加密
        return cfg
    return {}
