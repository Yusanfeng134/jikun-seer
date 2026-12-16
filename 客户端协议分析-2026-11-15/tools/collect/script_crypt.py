"""脚本包加密加载器（AES 替代：HMAC-CTR 流加密，纯标准库，无需第三方依赖）。

格式：`<方案名>.sfe` = 16 字节 salt + 加密后的 zip 字节
密钥：HMAC-SHA256(SECRET, salt + license)  —— 绑定激活码，无码解不开

用法：
    python script_crypt.py pack "E:\\...\\seer_cfg\\Peak\\实验室均衡阵容V67"
    python script_crypt.py unpack --license SF-xxx "某方案.sfe"
"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import shutil
import sys
import tempfile
import zipfile

SECRET = b"sanfeng-script-2026-v1"
RELEASE_CODE = "SF-RELEASE-2026"   # 仅开发调试用
STRICT_LICENSE = True              # True=只接受激活码解密（发行版）
MAGIC = b"SFE1"


def derive_key(license_code: str, salt: bytes) -> bytes:
    return hmac.new(SECRET, salt + license_code.encode("utf-8"), hashlib.sha256).digest()


def _keystream(key: bytes, n: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < n:
        out += hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:n])


def _xor(data: bytes, key: bytes) -> bytes:
    ks = _keystream(key, len(data))
    return bytes(a ^ b for a, b in zip(data, ks))


def pack(pkg_dir: str, out_path: str = "", license_code: str = "") -> str:
    """把脚本包目录打包加密为 .sfe"""
    pkg_dir = os.path.abspath(pkg_dir)
    name = os.path.basename(pkg_dir.rstrip("\\/"))
    out_path = out_path or (pkg_dir.rstrip("\\/") + ".sfe")
    salt = os.urandom(16)
    key = derive_key(license_code, salt)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(pkg_dir):
            for f in files:
                p = os.path.join(root, f)
                rel = os.path.relpath(p, pkg_dir)
                zf.write(p, rel)
    data = buf.getvalue()
    blob = MAGIC + salt + _xor(data, key)
    with open(out_path, "wb") as fh:
        fh.write(blob)
    return out_path


def unpack(sfe_path: str, license_code: str = "", dest: str = "") -> str:
    """解密 .sfe 到目标目录（默认临时目录），返回目录路径"""
    blob = open(sfe_path, "rb").read()
    if not blob.startswith(MAGIC):
        raise ValueError("不是有效的 .sfe 文件")
    salt = blob[4:20]
    codes = []
    if license_code:
        codes.append(license_code)
    try:
        import licensing
        lic = licensing.load_license()
        if lic and lic not in codes:
            codes.append(lic)
    except Exception:                                # noqa: BLE001
        pass
    if not STRICT_LICENSE and RELEASE_CODE not in codes:
        codes.append(RELEASE_CODE)
    data = None
    last_err = None
    for code in codes:
        try:
            cand = _xor(blob[20:], derive_key(code, salt))
            with zipfile.ZipFile(io.BytesIO(cand)) as _zf:
                _zf.namelist()
            data = cand
            break
        except Exception as e:                       # noqa: BLE001
            last_err = e
    if data is None:
        raise ValueError("无法解密（激活码不匹配）: %s" % last_err)
    dest = dest or tempfile.mkdtemp(prefix="sanfeng_sfe_")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        zf.extractall(dest)
    if not os.path.isdir(os.path.join(dest, "精灵出招")):
        for d in os.listdir(dest):
            cand = os.path.join(dest, d)
            if os.path.isdir(os.path.join(cand, "精灵出招")):
                return cand
    return dest


def is_sfe(path: str) -> bool:
    return path.lower().endswith(".sfe") and os.path.isfile(path)


def current_license() -> str:
    """优先客户激活码（一码一包）；无码时开发环境退回发行码。"""
    try:
        import licensing
        code = licensing.load_license()
        if code:
            return code
    except Exception:                                # noqa: BLE001
        pass
    return RELEASE_CODE


def load_package(package_path: str, license_code: str = "") -> str:
    """若为 .sfe 则解密到临时目录；否则原样返回。"""
    if not is_sfe(package_path):
        return package_path
    return unpack(package_path, license_code or current_license())


def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv:
        print("用法: pack <包目录> | unpack [--license CODE] <文件.sfe>")
        return 1
    cmd = argv[0]
    if cmd == "pack":
        out = pack(argv[1], license_code=current_license())
        print("已加密:", out, os.path.getsize(out), "字节")
        return 0
    if cmd == "unpack":
        lic = current_license()
        args = argv[1:]
        if args and args[0] == "--license":
            lic, args = args[1], args[2:]
        d = unpack(args[0], lic)
        print("已解密到:", d)
        return 0
    print("未知命令:", cmd)
    return 1


if __name__ == "__main__":
    sys.exit(main())
