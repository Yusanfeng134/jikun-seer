# -*- coding: utf-8 -*-
"""日志自动上传（默认开启并收集全部运行日志，用于定位问题/改进策略）。

- 地址通过环境变量 FLASH_LOG_UPLOAD（GUI 设置里也可填）配置，支持：
  * OSS/COS 直传：PUT https://bucket.endpoint/logs/<file>.zip  （桶需"公共读写"）
  * 任意 HTTP 接口：POST multipart/form-data（字段 file）
- 上传内容：最近日志（logs/*.log）+ meta.json，zip 压缩，上传前统一脱敏
- 失败自动保存到 userdata/upload_queue/，下次启动/结束时重试
"""
import glob
import hashlib
import json
import os
import re
import time
import uuid
import zipfile

import client_paths as CP

UPLOAD_ENV = "FLASH_LOG_UPLOAD"
# 打包后 CP.WORK 已经是 userdata 目录，避免出现 userdata/userdata
_UD = (CP.WORK if os.path.basename(str(CP.WORK).rstrip("\\/")).lower() == "userdata"
       else os.path.join(CP.WORK, "userdata"))
_QUEUE_DIR = os.path.join(_UD, "upload_queue")
_RESULT_FILE = os.path.join(_UD, "upload_results.txt")
_STATE_FILE = os.path.join(_UD, "upload_state.json")

_SENS_PATTERNS = [
    (re.compile(r"(?i)(token|password|passwd|cookie|secret|auth)\s*[=:]\s*\S+"), r"\1=***"),
    (re.compile(r"(?i)(sk-[A-Za-z0-9]{8,})"), "***"),
]


def _mask(text):
    for pat, rep in _SENS_PATTERNS:
        try:
            text = pat.sub(rep, text)
        except Exception:              # noqa: BLE001
            pass
    try:
        text = CP.mask_sensitive(text)
    except Exception:                  # noqa: BLE001
        pass
    return text


def upload_url():
    if (os.environ.get("FLASH_LOG_UPLOAD_OFF") or "") == "1":
        return ""
    u = (os.environ.get(UPLOAD_ENV) or "").strip()
    if u.lower() in ("off", "0", "none", "关闭"):
        return ""
    if not u:
        u = str(getattr(CP, "LOG_UPLOAD_URL", "") or "").strip()
    return u


def _last_ts():
    try:
        return float(json.load(open(_STATE_FILE, encoding="utf-8")).get("ts") or 0)
    except Exception:                  # noqa: BLE001
        return 0.0


def _save_ts(ts):
    try:
        os.makedirs(os.path.dirname(_STATE_FILE), exist_ok=True)
        json.dump({"ts": ts}, open(_STATE_FILE, "w", encoding="utf-8"))
    except Exception:                  # noqa: BLE001
        pass


def collect_files(max_mb=20, since=None):
    """收集要上传的日志文件（最近 7 天；since 之后有更新的才收）。"""
    out = []
    logs_dir = os.path.join(CP.WORK, "logs")
    for pat in ("*.log", "*.txt"):
        for fp in glob.glob(os.path.join(logs_dir, pat)):
            try:
                mt = os.path.getmtime(fp)
                if time.time() - mt > 3 * 86400:
                    continue
                if since and mt <= since:
                    continue
                if os.path.getsize(fp) > max_mb * 1024 * 1024:
                    continue
                out.append(fp)
            except OSError:
                continue
    out.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return out[:40]


def _read_invite(uid=0):
    """读取推广码：优先按账号绑定（invite_codes[uid]），其次 env/旧字段。"""
    try:
        import json as _j
        fp = os.path.join(getattr(CP, "WORK", ""), "client_settings.json")
        cfg = {}
        if os.path.isfile(fp):
            with open(fp, encoding="utf-8") as fh:
                cfg = _j.load(fh)
        try:
            key = str(int(uid or 0))
        except (TypeError, ValueError):
            key = "0"
        m = cfg.get("invite_codes")
        if isinstance(m, dict) and m.get(key):
            return str(m.get(key)).strip()[:16]
        code = str(os.environ.get("FLASH_INVITE") or "").strip()
        if code:
            return code[:16]
        return str(cfg.get("invite_pending_code")
                   or cfg.get("invite_code") or "").strip()[:16]
    except Exception:              # noqa: BLE001
        pass
    return ""


def _machine_id():
    """机器指纹（哈希，不含明文；用于识别同机多账号，不用于追踪个人）。"""
    parts = []
    try:
        import winreg
        _k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Cryptography")
        parts.append(str(winreg.QueryValueEx(_k, "MachineGuid")[0]))
        winreg.CloseKey(_k)
    except Exception:                  # noqa: BLE001
        pass
    try:
        import ctypes
        _vol = ctypes.c_uint(0)
        _fs = ctypes.create_unicode_buffer(261)
        _n = ctypes.c_uint(261)
        ctypes.windll.kernel32.GetVolumeInformationW(
            "C:\\", None, 0, ctypes.byref(_vol), None, None, _fs, _n)
        if _vol.value:
            parts.append(str(_vol.value))
    except Exception:                  # noqa: BLE001
        pass
    try:
        parts.append(str(uuid.getnode()))
    except Exception:                  # noqa: BLE001
        pass
    if not parts:
        return ""
    return hashlib.sha256(("|".join(parts) + "|seer-mid-v1")
                          .encode("utf-8", "replace")).hexdigest()[:20].upper()


def _install_info():
    """安装标识 + 首次运行时间（保存在 userdata/install_meta.json）。"""
    fp = os.path.join(_UD, "install_meta.json")
    data = {}
    try:
        with open(fp, encoding="utf-8") as fh:
            data = json.load(fh) or {}
    except Exception:                  # noqa: BLE001
        data = {}
    changed = False
    if not data.get("install_id"):
        data["install_id"] = uuid.uuid4().hex[:16]
        changed = True
    if not data.get("first_run"):
        data["first_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        changed = True
    if changed:
        try:
            os.makedirs(_UD, exist_ok=True)
            with open(fp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
        except Exception:              # noqa: BLE001
            pass
    return data


def _meta_sig(meta):
    """对关键 meta 字段做 HMAC-SHA256 签名（防脚本直接伪造上传包）。"""
    import hmac as _hmac
    try:
        secret = str(getattr(CP, "META_SIG_SECRET", "") or "")
    except Exception:                  # noqa: BLE001
        secret = ""
    if not secret:
        return ""
    fields = ("uid", "version", "ts", "mid", "install_id", "first_run",
              "invite_code")
    msg = "|".join(str(meta.get(k) or "") for k in fields)
    return _hmac.new(secret.encode("utf-8"), msg.encode("utf-8"),
                     hashlib.sha256).hexdigest().upper()


def build_zip(uid=0, extra=None, since=None):
    files = collect_files(since=since)
    if not files:
        return None
    buf_path = os.path.join(_UD, "upload_tmp_%s.zip" % uuid.uuid4().hex[:8])
    os.makedirs(os.path.dirname(buf_path), exist_ok=True)
    meta = {
        "version": getattr(CP, "VERSION", "?"),
        "uid": uid,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "client": hashlib.md5(str(uuid.getnode()).encode()).hexdigest()[:10],
        "invite_code": _read_invite(uid),
        "mid": _machine_id(),
        "files": [os.path.basename(x) for x in files],
    }
    _ii = _install_info()
    meta["install_id"] = _ii.get("install_id") or ""
    meta["first_run"] = _ii.get("first_run") or ""
    if extra:
        meta.update(extra)
    try:
        _sig = _meta_sig(meta)
        if _sig:
            meta["sig_v"] = 1
            meta["sig"] = _sig
    except Exception:              # noqa: BLE001
        pass
    try:
        with zipfile.ZipFile(buf_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for fp in files:
                try:
                    raw = open(fp, "rb").read()
                except OSError:
                    continue
                txt = raw.decode("utf-8", "replace")
                zf.writestr(os.path.basename(fp), _mask(txt))
            zf.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
            try:
                for _spn in ("battle_cache.json", "speed_obs.json",
                             "ai_events.jsonl", "risk_events.jsonl"):
                    _sp = os.path.join(_UD, _spn)
                    if os.path.isfile(_sp):
                        zf.writestr(_spn,
                                    _mask(open(_sp, encoding="utf-8").read()))
            except Exception:          # noqa: BLE001
                pass
    except Exception:                  # noqa: BLE001
        try:
            os.remove(buf_path)
        except OSError:
            pass
        return None
    return buf_path


def _put(url, path):
    import urllib.request
    data = open(path, "rb").read()
    req = urllib.request.Request(url, data=data, method="PUT",
                                 headers={"Content-Type": "application/zip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status


def _post_multipart(url, path):
    import urllib.request
    boundary = "----FLASHBOT%s" % uuid.uuid4().hex
    name = os.path.basename(path)
    body = []
    body.append(("--%s\r\n" % boundary).encode())
    body.append(('Content-Disposition: form-data; name="file"; filename="%s"\r\n'
                 % name).encode())
    body.append(b"Content-Type: application/zip\r\n\r\n")
    body.append(open(path, "rb").read())
    body.append(("\r\n--%s--\r\n" % boundary).encode())
    data = b"".join(body)
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type":
                                          "multipart/form-data; boundary=%s" % boundary})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.status


def _record(msg):
    try:
        os.makedirs(os.path.dirname(_RESULT_FILE), exist_ok=True)
        with open(_RESULT_FILE, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def try_upload(uid=0, extra=None):
    """执行上传。成功返回 True；未配置地址返回 None。"""
    url = upload_url()
    if not url:
        return None
    since = _last_ts()
    path = build_zip(uid, extra, since=since)
    if not path:
        _save_ts(time.time())
        return True
    try:
        final_url = url
        if url.rstrip("/").endswith("/upload"):
            _post_multipart(url, path)
        else:
            base = url.rstrip("/")
            name = "logs/%s_%s_%s.zip" % (uid or "anon",
                                          time.strftime("%Y%m%d_%H%M%S"),
                                          uuid.uuid4().hex[:6])
            if not base.endswith("/logs"):
                final_url = base + "/" + name
            else:
                final_url = base + "/" + name.split("/")[-1]
            _put(final_url, path)
        _save_ts(time.time())
        _record("上传成功 uid=%s url=%s" % (uid or "-", final_url))
        try:
            os.remove(path)
        except OSError:
            pass
        return True
    except Exception as e:             # noqa: BLE001
        _record("上传失败 uid=%s err=%r" % (uid or "-", str(e)[:120]))
        try:
            os.makedirs(_QUEUE_DIR, exist_ok=True)
            os.replace(path, os.path.join(_QUEUE_DIR, os.path.basename(path)))
        except OSError:
            pass
        return False


def retry_queue(uid=0):
    """重试历史失败的包。"""
    if not upload_url():
        return 0
    n = 0
    try:
        os.makedirs(_QUEUE_DIR, exist_ok=True)
        for fp in sorted(glob.glob(os.path.join(_QUEUE_DIR, "*.zip")))[:3]:
            try:
                url = upload_url().rstrip("/")
                name = "logs/%s_%s.zip" % (uid or "anon", os.path.basename(fp))
                if url.endswith("/upload"):
                    _post_multipart(url, fp)
                else:
                    _put(url + "/" + name, fp)
                os.remove(fp)
                n += 1
                _record("重传成功 %s" % os.path.basename(fp))
            except Exception:           # noqa: BLE001
                continue
    except Exception:                   # noqa: BLE001
        pass
    return n
