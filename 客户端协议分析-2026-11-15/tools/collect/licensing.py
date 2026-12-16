"""激活码体系 v2：Ed25519 非对称签名（客户端只存公钥，无法伪造）。

码格式：SF2-<base32(payload_json)>-<base32(sig64)>
兼容旧版：SF-...（HMAC）仍可校验，但标记为 legacy。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import random
import string
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

import paths  # noqa: E402

PRIV_PATH = r"E:\seer研究室\keys\license_private.key"
PUB_CANDIDATES = [
    os.path.join(_HERE, "license_pub.key"),
    os.path.join(paths.RUNTIME, "license_pub.key"),
    os.path.join(paths.DATA, "license_pub.key"),
]
LEGACY_SECRET = b"sanfeng-peak-2026-v1-hmac-key-do-not-share"
B32 = base64.b32encode
B32D = base64.b32decode


# ---------------------------------------------------------------- 密钥
def _load_pub():
    for p in PUB_CANDIDATES:
        try:
            if os.path.exists(p):
                return bytes(open(p, "rb").read())
        except Exception:                            # noqa: BLE001
            continue
    return None


def _load_priv():
    try:
        if os.path.exists(PRIV_PATH):
            return bytes(open(PRIV_PATH, "rb").read())
    except Exception:                                # noqa: BLE001
        pass
    return None


# ---------------------------------------------------------------- 签名
def _sign(payload: dict) -> bytes:
    """用私钥签名（发卡端）。"""
    from nacl.signing import SigningKey
    sk = SigningKey(_load_priv())
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return bytes(sk.sign(body).signature)


def _verify(payload: dict, sig: bytes) -> bool:
    """用公钥验签（客户端）。"""
    pk = _load_pub()
    if not pk:
        return False
    try:
        from nacl.signing import VerifyKey
        from nacl.exceptions import BadSignatureError
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        try:
            VerifyKey(pk).verify(body, sig)
            return True
        except BadSignatureError:
            return False
    except Exception:                                # noqa: BLE001
        return False


# ---------------------------------------------------------------- 机器码
def machine_id() -> str:
    parts = []
    try:
        out = subprocess.run(["cmd", "/c", "vol", "C:"],
                             capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            if ":" in line and "-" in line:
                parts.append(line.split(":")[-1].strip())
    except Exception:                                # noqa: BLE001
        pass
    try:
        parts.append(os.environ.get("PROCESSOR_IDENTIFIER", ""))
        parts.append(os.environ.get("COMPUTERNAME", ""))
        parts.append(platform.machine())
    except Exception:                                # noqa: BLE001
        pass
    return hashlib.sha256("|".join(parts).encode("utf-8", "ignore")).hexdigest()[:16]


# ---------------------------------------------------------------- 发卡
def make_key(days: int = 30, features: str = "all", machine: str = "",
             uid: str = "") -> str:
    if not _load_priv():
        raise RuntimeError("找不到私钥 %s（发卡端才有）" % PRIV_PATH)
    exp = time.strftime("%Y%m%d", time.localtime(time.time() + days * 86400))
    payload = {
        "e": exp,
        "f": features,
        "m": (machine or "")[:12].upper(),
        "u": uid,
        "n": "".join(random.choices(string.ascii_uppercase + string.digits, k=6)),
        "v": 2,
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = _sign(payload)
    return "SF2-%s-%s" % (B32(body).decode().rstrip("="), B32(sig).decode().rstrip("="))


# ---------------------------------------------------------------- 校验
def _unpack(code: str):
    """返回 (payload, sig, version) 或 None。"""
    code = (code or "").strip().upper().replace(" ", "")
    if code.startswith("SF2-"):
        parts = code.split("-")
        if len(parts) != 3:
            return None
        try:
            b32 = parts[1]
            body = B32D(b32 + "=" * ((8 - len(b32) % 8) % 8))
            payload = json.loads(body.decode())
            sig = B32D(parts[2] + "=" * ((8 - len(parts[2]) % 8) % 8))
        except Exception:                            # noqa: BLE001
            return None
        return payload, sig, 2
    if code.startswith("SF-"):
        # 旧版 HMAC 兼容
        parts = code.split("-")
        if len(parts) != 3:
            return None
        try:
            b32 = parts[1]
            body = B32D(b32 + "=" * ((8 - len(b32) % 8) % 8))
            payload = json.loads(body.decode())
        except Exception:                            # noqa: BLE001
            return None
        return payload, parts[2].encode(), 1
    return None


def verify_key(code: str, check_machine: bool = True):
    got = _unpack(code)
    if not got:
        return False, "激活码格式错误"
    payload, sig, ver = got

    if ver == 2:
        if not _verify(payload, sig):
            return False, "签名校验失败（激活码无效或被篡改）"
    else:
        import hmac
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        want = hmac.new(LEGACY_SECRET, body, hashlib.sha256).hexdigest()[:8]
        if want != sig.decode(errors="ignore"):
            return False, "旧版激活码校验失败"

    exp = str(payload.get("e") or "")
    try:
        exp_ts = time.mktime(time.strptime(exp, "%Y%m%d"))
    except Exception:                                # noqa: BLE001
        return False, "激活码到期字段异常"
    if time.time() > exp_ts + 86400:
        return False, "激活码已过期（%s）" % exp

    mid = machine_id()
    want_m = (payload.get("m") or "").upper()
    if check_machine and want_m and not mid.upper().startswith(want_m):
        return False, "激活码与当前机器不匹配（本机 %s）" % mid
    return True, {"expire": exp, "features": payload.get("f"),
                  "uid": payload.get("u"), "machine": want_m,
                  "machine_now": mid, "version": ver}


# ---------------------------------------------------------------- 本地存储
def save_license(code: str):
    try:
        from seer_client import load_cfg, save_cfg
        cfg = dict(load_cfg() or {})
        cfg["license"] = code
        cfg["license_saved"] = time.strftime("%Y-%m-%dT%H:%M")
        save_cfg(cfg)
        return True
    except Exception:                                # noqa: BLE001
        return False


def load_license() -> str:
    try:
        from seer_client import load_cfg
        return (load_cfg() or {}).get("license") or ""
    except Exception:                                # noqa: BLE001
        return ""


def status() -> tuple:
    code = load_license()
    if not code:
        return False, "未激活", None
    ok, info = verify_key(code)
    if not ok:
        return False, info, None
    return True, "已激活，到期 %s（v%s 签名）" % (info["expire"], info.get("version")), info


if __name__ == "__main__":
    print("机器码:", machine_id())
    print("公钥:", (_load_pub() or b"").hex()[:32], "…")
    k = make_key(30)
    print("示例激活码:", k[:60], "…")
    print("校验:", verify_key(k))
