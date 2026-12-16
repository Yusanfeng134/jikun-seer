# -*- coding: utf-8 -*-
"""结构化风控埋点（v1.7.0）。

与普通 .log 不同：每行一条 JSON，后台可以直接统计/筛选/画时间线。
只采集客户端可观测事件，不上传账号密码/明文 IP；机器指纹沿用已有 mid。

事件示例：
- enter_peak_attempt / enter_peak_ok / enter_peak_rejected / enter_peak_timeout
- match_found / match_rejected_45139 / match_timeout
- bp_fallback / hp_unknown / anomaly_abort / risk_abort
- session_open / session_closed / cooldown_set / account_switch
"""
import json
import os
import time
import uuid

import client_paths as CP

_UD = (CP.WORK if os.path.basename(str(CP.WORK).rstrip("\\/")).lower() == "userdata"
       else os.path.join(str(CP.WORK), "userdata"))
_PATH = os.path.join(_UD, "risk_events.jsonl")
_SESSION = uuid.uuid4().hex[:12]
_MAX_BYTES = 4 * 1024 * 1024
_KEEP_LINES = 2500


def _rotate():
    try:
        if os.path.isfile(_PATH) and os.path.getsize(_PATH) > _MAX_BYTES:
            lines = open(_PATH, encoding="utf-8", errors="replace").readlines()
            with open(_PATH, "w", encoding="utf-8") as fh:
                fh.writelines(lines[-_KEEP_LINES:])
    except OSError:
        pass


def record(kind, uid=0, **fields):
    """写一条风控事件；任何异常都不能影响客户端。"""
    try:
        try:
            uid = int(uid or 0)
        except (TypeError, ValueError):
            uid = 0
        now = time.time()
        item = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "ts_ms": round(now * 1000),
            "uid": uid,
            "version": str(getattr(CP, "VERSION", "?")),
            "session": _SESSION,
            "pid": os.getpid(),
            "kind": str(kind or "")[:60],
        }
        for k, v in (fields or {}).items():
            if v is None:
                continue
            if isinstance(v, (set, tuple)):
                v = list(v)
            item[str(k)[:40]] = v
        os.makedirs(_UD, exist_ok=True)
        _rotate()
        with open(_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
    except Exception:                  # noqa: BLE001
        pass


def path():
    return _PATH


# ---------- v1.7.1：网络/IP 哈希（只存哈希，不存明文 IP） ----------
def _hash_net(text):
    try:
        import hashlib
        import hmac
        val = str(text or "").strip()
        if not val:
            return ""
        secret = str(getattr(CP, "META_SIG_SECRET", "") or "JK_SEER_NET")
        return hmac.new(secret.encode("utf-8"), val.encode("utf-8"),
                        hashlib.sha256).hexdigest()[:24].upper()
    except Exception:                  # noqa: BLE001
        return ""


def _public_ip_hash(fetch=True):
    """获取出口公网 IP 的哈希；缓存 24 小时，多源回退，失败返回空。"""
    import json as _j
    import re as _re
    cache = os.path.join(_UD, "ip_hash_cache.json")
    try:
        if os.path.isfile(cache):
            d = _j.load(open(cache, encoding="utf-8"))
            if time.time() - float(d.get("ts") or 0) < 86400 and d.get("hash"):
                return str(d.get("hash"))
    except Exception:                  # noqa: BLE001
        pass
    if not fetch:
        return ""
    urls = (
        "https://api.ipify.org?format=text",
        "https://api64.ipify.org?format=text",
        "https://ipinfo.io/ip",
        "https://ifconfig.me/ip",
        "https://icanhazip.com",
        "http://ip-api.com/line/?fields=query",
    )
    ua = "SeerPeakClient/%s" % getattr(CP, "VERSION", "?")
    ip = ""
    for url in urls:
        try:
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=2.0) as r:
                raw = r.read(256).decode("ascii", "ignore")
            m = _re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-fA-F:]{6,}\b", raw)
            if m:
                ip = m.group(0)
                break
        except Exception:              # noqa: BLE001
            continue
    h = _hash_net(ip)
    if h:
        try:
            _j.dump({"ts": time.time(), "hash": h},
                    open(cache, "w", encoding="utf-8"))
        except OSError:
            pass
    return h


def net_context(uid=0, server_ip="", server_port=0, sock=None):
    """记录本次会话的网络环境哈希（游戏服/IP/本地出口）。"""
    if str(os.environ.get("FLASH_IP_HASH", "1")) == "0":
        return
    local_ip = ""
    try:
        if sock is not None:
            local_ip = str(sock.getsockname()[0])
    except Exception:                  # noqa: BLE001
        local_ip = ""
    record("network_context", uid=uid,
           server_ip_hash=_hash_net(server_ip),
           server_port=int(server_port or 0),
           local_ip_hash=_hash_net(local_ip),
           pub_ip_hash=_public_ip_hash(fetch=False))


def net_context_async(uid=0):
    """后台刷新公网 IP 哈希（不阻塞登录）。"""
    if str(os.environ.get("FLASH_IP_HASH", "1")) == "0":
        return
    try:
        import threading
        def _run():
            h = _public_ip_hash(fetch=True)
            if h:
                record("network_pub_ip", uid=uid, pub_ip_hash=h)
            else:
                record("network_pub_ip_failed", uid=uid)
        threading.Thread(target=_run, daemon=True).start()
    except Exception:                  # noqa: BLE001
        pass
