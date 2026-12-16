# -*- coding: utf-8 -*-
"""从本机官方客户端缓存导入 refresh_token（400 人分发用登录方案）。

原理：官方启动器/微端登录后，refresh_token 写入 Chromium LevelDB：
  JSON 字段：uid / expireDat / refreshTokenString / duid / loginType

对外接口：
  scan_tokens() -> {uid: entry}
  import_token(uid) -> (ok, message, entry)
  load_saved(uid)   -> entry or None      # DPAPI 加密保存的凭据
  save_saved(entry) -> None
"""
import glob
import json
import os
import re
import time

import client_paths as _CP

WORK = _CP.WORK
CRED_DIR = os.path.join(WORK, "user_creds")
APPID = "20210906002"

CANDIDATE_GLOBS = [
    os.path.expandvars(
        r"%USERPROFILE%\AppData\LocalLow\taomee\赛尔号\Vuplex.WebView"
        r"\chromium-cache\Local Storage\leveldb"),
    os.path.expandvars(
        r"%LOCALAPPDATA%\com.taomee.somua\EBWebView\Default\Local Storage\leveldb"),
    os.path.expandvars(r"%APPDATA%\SeerLauncher\Local Storage\leveldb"),
    os.path.expandvars(r"%LOCALAPPDATA%\SeerLauncher\Local Storage\leveldb"),
    os.path.expandvars(r"%USERPROFILE%\AppData\LocalLow\taomee\*\Vuplex.WebView"
                       r"\chromium-cache\Local Storage\leveldb"),
    os.path.expandvars(r"%LOCALAPPDATA%\taomee\*\Local Storage\leveldb"),
]

_ENTRY_RE = re.compile(rb'\{[^{}]{0,600}?"expireDat"[^{}]{0,600}?\}')


def _candidate_dirs():
    seen = set()
    out = []
    for pat in CANDIDATE_GLOBS:
        for d in glob.glob(pat):
            if os.path.isdir(d) and d not in seen:
                seen.add(d)
                out.append(d)
    return out


def scan_tokens():
    """扫描所有候选 LevelDB，返回 {uid: entry}（每个 uid 保留 expireDat 最新）。"""
    found = {}
    for d in _candidate_dirs():
        for fn in os.listdir(d):
            if not (fn.endswith(".log") or fn.endswith(".ldb")):
                continue
            fp = os.path.join(d, fn)
            try:
                data = open(fp, "rb").read()
            except OSError:
                continue
            if b"refreshTokenString" not in data:
                continue
            for m in _ENTRY_RE.finditer(data):
                try:
                    j = json.loads(m.group(0).decode("utf-8", "replace"))
                except Exception:  # noqa: BLE001
                    continue
                uid = str(j.get("uid") or "")
                rt = j.get("refreshTokenString")
                if not uid or not rt:
                    continue
                try:
                    exp = int(j.get("expireDat") or 0)
                except Exception:  # noqa: BLE001
                    exp = 0
                ent = {
                    "uid": uid,
                    "refresh_token": rt,
                    "duid": j.get("duid") or "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
                    "expire_dat": exp,
                    "appid": APPID,
                    "source": fp,
                    "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                old = found.get(uid)
                if old is None or exp >= old.get("expire_dat", 0):
                    found[uid] = ent
    return found


def _dpapi():
    """返回 (protect, unprotect) 或 (None, None)。"""
    try:
        import ctypes
        import ctypes.wintypes as wt
    except Exception:  # noqa: BLE001
        return None, None

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    entropy = b"seer-client-cred-v1"

    def _blob(data):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def protect(data):
        try:
            crypt32 = ctypes.windll.crypt32
            inb, _b1 = _blob(data)
            ent, _b2 = _blob(entropy)
            out = _Blob()
            ok = crypt32.CryptProtectData(ctypes.byref(inb), None,
                                          ctypes.byref(ent), None, None, 0,
                                          ctypes.byref(out))
            if not ok:
                return None
            try:
                return ctypes.string_at(out.pbData, out.cbData)
            finally:
                ctypes.windll.kernel32.LocalFree(out.pbData)
        except Exception:  # noqa: BLE001
            return None

    def unprotect(data):
        try:
            crypt32 = ctypes.windll.crypt32
            inb, _b1 = _blob(data)
            ent, _b2 = _blob(entropy)
            out = _Blob()
            ok = crypt32.CryptUnprotectData(ctypes.byref(inb), None,
                                            ctypes.byref(ent), None, None, 0,
                                            ctypes.byref(out))
            if not ok:
                return None
            try:
                return ctypes.string_at(out.pbData, out.cbData)
            finally:
                ctypes.windll.kernel32.LocalFree(out.pbData)
        except Exception:  # noqa: BLE001
            return None

    return protect, unprotect


def _enc_path(uid):
    return os.path.join(CRED_DIR, "%s.enc" % uid)


def save_saved(entry):
    os.makedirs(CRED_DIR, exist_ok=True)
    protect, _ = _dpapi()
    raw = json.dumps(entry, ensure_ascii=False).encode("utf-8")
    data = protect(raw) if protect else raw
    if data is None:
        return False
    try:
        with open(_enc_path(entry["uid"]), "wb") as fh:
            fh.write(data)
        return True
    except OSError:
        return False


def load_saved(uid):
    p = _enc_path(uid)
    if not os.path.isfile(p):
        return None
    try:
        raw = open(p, "rb").read()
    except OSError:
        return None
    _, unprotect = _dpapi()
    data = None
    if unprotect:
        data = unprotect(raw)
    if data is None:
        data = raw
    try:
        ent = json.loads(data.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if str(ent.get("uid")) != str(uid) or not ent.get("refresh_token"):
        return None
    return ent


def write_plain_cred(entry, token=None):
    """写 flash_bot 使用的 cred_<uid>_fresh.json。"""
    cred = {
        "uid": entry["uid"],
        "token": token or "",
        "refresh_token": entry["refresh_token"],
        "duid": entry.get("duid") or "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk",
        "appid": APPID,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    p = os.path.join(WORK, "cred_%s_fresh.json" % entry["uid"])
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(cred, fh, ensure_ascii=False, indent=1)
    return p


def refresh_entry(entry):
    """刷新 refresh_token → token，返回 (ok, msg)。"""
    import sys
    for p in (r"C:\pktcap", r"C:\pktcap\client", WORK):
        if p not in sys.path:
            sys.path.insert(0, p)
    try:
        import tmf_client as C
    except Exception as e:  # noqa: BLE001
        return False, "网络模块不可用: %r" % (str(e)[:80],)
    try:
        r, err = C.refresh_token(str(entry["uid"]), entry["refresh_token"],
                                 entry["duid"], APPID)
    except Exception as e:  # noqa: BLE001
        return False, "刷新异常: %r" % (str(e)[:80],)
    if not r:
        return False, "refresh_token 失效（%s）" % (str(err)[:60],)
    entry["refresh_token"] = r.get("refresh_token") or entry["refresh_token"]
    entry["expire_dat"] = int(time.time() * 1000) + 7200 * 1000
    write_plain_cred(entry, token=r.get("token"))
    save_saved(entry)
    return True, "刷新成功"


def import_token(uid):
    """登录入口：优先本地缓存，其次 DPAPI 已保存凭据。

    返回 (ok, message)
    """
    uid = str(uid)
    ent = scan_tokens().get(uid)
    if ent is None:
        ent = load_saved(uid)
        if ent is None:
            return False, ("未找到该账号的登录缓存。\n\n"
                           "请先用官方启动器/微端登录一次该账号，再回来点「登录」。")
    ok, msg = refresh_entry(ent)
    if ok:
        return True, "已导入并刷新 token（来源：%s）" % (
            os.path.basename(os.path.dirname(ent.get("source", ""))) or "本地保存")
    # 缓存失败时退回 DPAPI 保存的旧凭据
    saved = load_saved(uid)
    if saved and saved.get("refresh_token") != ent.get("refresh_token"):
        ok2, msg2 = refresh_entry(saved)
        if ok2:
            return True, "已使用本地保存的凭据登录"
        return False, msg + "；" + msg2
    return False, msg


if __name__ == "__main__":
    import sys
    uids = sys.argv[1:] or []
    tokens = scan_tokens()
    print("发现缓存账号 %d 个:" % len(tokens))
    for u, e in sorted(tokens.items(), key=lambda kv: -kv[1]["expire_dat"]):
        print("  uid=%s expireDat=%s source=%s"
              % (u, e["expire_dat"], os.path.basename(e["source"])))
    for u in uids:
        ok, msg = import_token(u)
        print("import %s -> %s %s" % (u, ok, msg))
