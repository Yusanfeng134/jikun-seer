# -*- coding: utf-8 -*-
"""推广码：生成/解析/校验（客户端 v1.2.6+）。

设计：
- 每个用户用自己的 UID 生成专属推广码（离线可算、无需联网注册）：
    J + base32(uid, 7 位) + 2 位校验 = 10 位
- 新用户填码时：本地校验通过 → 立即有效（无需联网）；
- 后台/管理员发的特殊码（如 JK7F3Q）：通过 OSS invites.json 白名单校验；
- 断网且本地校验不过 → 返回 offline（不阻断）。
"""
import json
import time
import zlib

import client_paths as CP

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # Crockford base32
_TIMEOUT = 6.0
_CACHE = {"ts": 0.0, "codes": None}


def _checksum(uid):
    crc = zlib.crc32(("JKSEER:%d" % int(uid)).encode("utf-8")) % 1024
    return ALPHABET[crc % 32] + ALPHABET[(crc // 32) % 32]


def make_code(uid):
    """由 UID 生成推广码（10 位）。"""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return ""
    if uid <= 0:
        return ""
    num, body = uid, []
    for _ in range(7):
        body.append(ALPHABET[num % 32])
        num //= 32
    if num:
        return ""
    return "J" + "".join(reversed(body)) + _checksum(uid)


def decode(code):
    """从推广码解析 UID；不是本机生成格式或校验失败返回 None。"""
    c = str(code or "").strip().upper()
    if len(c) != 10 or not c.startswith("J"):
        return None
    body, chk = c[1:8], c[8:10]
    uid = 0
    try:
        for ch in body:
            uid = uid * 32 + ALPHABET.index(ch)
    except ValueError:
        return None
    if uid <= 0:
        return None
    if chk != _checksum(uid):
        return None
    return uid


def _invites_url():
    import os
    u = str(os.environ.get("FLASH_INVITE_URL") or "").strip()
    if u:
        return u
    base = str(getattr(CP, "UPDATE_URL", "") or "").strip()
    if "/" in base:
        return base.rsplit("/", 1)[0] + "/invites.json"
    return ""


def _fetch(timeout=_TIMEOUT):
    url = _invites_url()
    if not url:
        return None
    import urllib.request
    req = urllib.request.Request(
        url, headers={"Cache-Control": "no-cache",
                      "User-Agent": "SeerPeakClient/%s" %
                      getattr(CP, "VERSION", "?")})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(500000)
    data = json.loads(raw.decode("utf-8", "replace"))
    codes = data.get("codes") or {}
    if isinstance(codes, list):
        codes = {str(x): "" for x in codes}
    if not isinstance(codes, dict):
        return None
    return {str(k).strip().upper(): str(v) for k, v in codes.items()}


def verify(code, timeout=_TIMEOUT):
    """校验推广码，返回 (status, msg)：valid / invalid / offline / empty。"""
    global _CACHE
    c = str(code or "").strip().upper()
    if not c:
        return "empty", ""
    if not (4 <= len(c) <= 16) or any(
            ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" for ch in c):
        return "invalid", "推广码格式不对（应为 4-16 位字母/数字）"
    # 1) 本机生成码：离线校验
    uid = decode(c)
    if uid:
        return "valid", "推广码有效（推广人 UID %d）" % uid
    # 2) 管理员特殊码：OSS 白名单
    now = time.time()
    try:
        if _CACHE["codes"] is not None and now - _CACHE["ts"] < 1800:
            codes = _CACHE["codes"]
        else:
            codes = _fetch(timeout)
            _CACHE = {"ts": now, "codes": codes}
    except Exception:              # noqa: BLE001
        codes = _CACHE["codes"]
    if codes is None:
        return "offline", "网络异常，暂时无法校验推广码（可稍后重试）"
    if c in codes:
        name = codes.get(c) or ""
        return "valid", ("推广码有效" + ("（%s）" % name if name else ""))
    return "invalid", "推广码不存在，请核对推广人给你的码"


def codes_url():
    return _invites_url()
