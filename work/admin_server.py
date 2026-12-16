# -*- coding: utf-8 -*-
"""赛尔号客户端 · 分发管理后台 v2（本地 Web，端口 8765）

功能：
  概览（趋势/版本/异常） / 账号 / 对局明细 / 按天趋势 / 异常事件 / 日志文件 /
  错误行 / 配置（OSS·AK·同步） / 发布管理（版本/蓝奏云链接/更新地址/公告草稿） /
  CSV 导出 / 手动同步 / 连接测试

数据来源：阿里云 OSS 日志桶（RAM 只读 AK），客户端每 5 局自动上传脱敏日志 zip。
纯标准库实现，无需 pip 依赖。启动：python -X utf8 work\\admin_server.py
"""
from __future__ import annotations

import base64
import csv
import glob
import hashlib
import hmac
import html
import io
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    import admin_profiles as _AP
except Exception:  # noqa: BLE001
    _AP = None

WORK = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(WORK, "admin_cfg.json")
RELEASE_PATH = os.path.join(WORK, "admin_release.json")
RELEASE_HISTORY_PATH = os.path.join(WORK, "admin_release_history.json")
FEEDBACK_PATH = os.path.join(WORK, "admin_feedback.json")
FEEDBACK_SEEN_PATH = os.path.join(WORK, "admin_feedback_seen.json")
SPEED_PATH = os.path.join(WORK, "admin_speed.json")
RISK_KB_PATH = os.path.join(WORK, "risk_knowledge.json")
AI_PATH = os.path.join(WORK, "admin_ai.json")
NOTES_PATH = os.path.join(WORK, "admin_notes.json")
BATCH_PATH = os.path.join(WORK, "admin_batches.json")
OPS_LOG = os.path.join(WORK, "admin_ops.log")
RISK_EVENTS_PATH = os.path.join(WORK, "admin_risk_events.json")
RISK_OVERRIDE_PATH = os.path.join(WORK, "admin_risk_override.json")
ENV_OVERRIDE_PATH = os.path.join(WORK, "admin_env_override.json")
COOLDOWN_CLEAR_PATH = os.path.join(WORK, "admin_cooldown_clear.json")
GUIDE_PATH = os.path.join(WORK, "更新失败排查指引.md")


def _op(msg):
    try:
        with open(OPS_LOG, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass
ACCOUNT_TAGS = ("", "主号", "测试号", "被封", "正常", "其他")
MONSTER_NAMES = {}


def _load_notes():
    try:
        d = json.load(open(NOTES_PATH, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:                  # noqa: BLE001
        return {}


def _save_notes(notes):
    try:
        _save_json(NOTES_PATH, notes)
    except Exception:                  # noqa: BLE001
        pass


def _load_monsters():
    if MONSTER_NAMES:
        return
    cand = [os.environ.get("FLASH_MONSTERS"),
            os.path.join(WORK, "..", "seer_cfg", "json", "Monsters2.ini"),
            os.path.join(WORK, "package_data", "seer_cfg", "json",
                         "Monsters2.ini")]
    for path in cand:
        if not path or not os.path.isfile(path):
            continue
        try:
            txt = open(path, "rb").read().decode("gbk", "replace")
        except OSError:
            continue
        cur = None
        for line in txt.splitlines():
            line = line.strip()
            mm = re.match(r"\[(\d+)\]", line)
            if mm:
                cur = int(mm.group(1))
                continue
            if cur is None or not line.lower().startswith("name="):
                continue
            nm = line.split("=", 1)[1].strip()
            if nm:
                MONSTER_NAMES[cur] = nm
        if MONSTER_NAMES:
            return


def _sp_label(sid):
    try:
        sid = int(sid or 0)
    except (TypeError, ValueError):
        return str(sid)
    _load_monsters()
    nm = MONSTER_NAMES.get(sid) or ""
    return ("%04X·%s" % (sid, nm)) if nm else ("%04X" % sid)
SKILL_META = {}


def _load_skills():
    """技能 ID -> {name, category_name, power}；优先 skill_effects.json。"""
    if SKILL_META:
        return SKILL_META
    cands = [os.path.join(WORK, "skill_effects.json"),
             os.path.join(WORK, "..", "seer_cfg", "json", "moves.ini"),
             os.path.join(WORK, "package_data", "seer_cfg", "json", "moves.ini")]
    cat_map = {"1": "物理", "2": "特殊", "4": "属性"}
    for path in cands:
        if not path or not os.path.isfile(path):
            continue
        try:
            moves = {}
            if path.lower().endswith(".json"):
                d = json.load(open(path, encoding="utf-8"))
                moves = d.get("moves") or {}
            else:
                cur = None
                tmp = {}
                txt = open(path, "rb").read().decode("gbk", "replace")
                for line in txt.splitlines():
                    line = line.strip()
                    m = re.match(r"\[(\d+)\]", line)
                    if m:
                        if cur is not None:
                            moves[cur] = tmp
                        cur = int(m.group(1))
                        tmp = {}
                        continue
                    if cur is None or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    tmp[k.strip().lower()] = v.strip()
                if cur is not None:
                    moves[cur] = tmp
            for k, v in moves.items():
                try:
                    ki = int(k)
                except (TypeError, ValueError):
                    continue
                if not isinstance(v, dict) or not v.get("name"):
                    continue
                cat = str(v.get("category_name") or "")
                if not cat:
                    cat = cat_map.get(str(v.get("category") or ""), "")
                SKILL_META[ki] = {"name": str(v.get("name") or ""),
                                  "category_name": cat,
                                  "power": v.get("power")}
            if SKILL_META:
                return SKILL_META
        except Exception:              # noqa: BLE001
            continue
    return SKILL_META


ALERT_HISTORY_PATH = os.path.join(WORK, "admin_cache", "alert_history.json")
SYNC_STATS_PATH = os.path.join(WORK, "admin_cache", "sync_stats.json")
FEEDBACK_CATS = ("崩溃/报错", "超时判负", "匹配被拒", "换宠卡住",
                 "出招异常", "闪退/卡死", "体验建议", "其他")
FEEDBACK_STATUS = ("open", "fixed", "ignored")
CACHE_DIR = os.path.join(WORK, "admin_cache")
LOG_DIR = os.path.join(CACHE_DIR, "logs")
PARSED_PATH = os.path.join(CACHE_DIR, "parsed.json")
INDEX_PATH = os.path.join(CACHE_DIR, "oss_index.json")
LOCK = threading.Lock()

DEFAULT_CFG = {
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "seer-logs-2026",
    "ak_id": "",
    "ak_secret": "",
    "port": 8765,
    "auto_sync_min": 1,
    "update_bucket": "seer-peak-2026",
    "update_endpoint": "oss-cn-beijing.aliyuncs.com",
    "update_prefix": "seer/",
}
LAST_PUBLISH = {"ts": "", "version": "", "ok": False, "msg": "尚未通过后台发布过"}
SYNC_STATS = {"last": "", "last_dur": 0.0, "last_added": 0, "last_err": "",
              "history": []}
ALERT_HISTORY = []
try:
    _ss = _load_json(SYNC_STATS_PATH, None)
    if isinstance(_ss, dict):
        for _k in ("last", "last_dur", "last_added", "last_err", "history"):
            if _k in _ss:
                SYNC_STATS[_k] = _ss[_k]
except Exception:                  # noqa: BLE001
    pass
try:
    _ah = _load_json(ALERT_HISTORY_PATH, None)
    if isinstance(_ah, list):
        ALERT_HISTORY[:] = _ah[-500:]
except Exception:                  # noqa: BLE001
    pass


def _record_sync(dur, added, err):
    SYNC_STATS.update({"last": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "last_dur": round(dur, 2),
                       "last_added": added,
                       "last_err": err or ""})
    SYNC_STATS["history"].append({"ts": SYNC_STATS["last"],
                                  "dur": round(dur, 2), "added": added,
                                  "err": err or ""})
    del SYNC_STATS["history"][:-50]
    try:
        _save_json(SYNC_STATS_PATH, SYNC_STATS)
    except Exception:              # noqa: BLE001
        pass


def _record_alerts(msgs):
    if not msgs:
        return
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    _now_t = time.time()
    for level, msg in msgs:
        _dup = False
        for old in reversed(ALERT_HISTORY[-50:]):
            if old.get("msg") != msg:
                continue
            try:
                if (_now_t - time.mktime(time.strptime(
                        old.get("ts") or "", "%Y-%m-%d %H:%M:%S"))) < 3600:
                    _dup = True
            except Exception:      # noqa: BLE001
                pass
            break
        if not _dup:
            ALERT_HISTORY.append({"ts": now, "level": level, "msg": msg})
            try:
                _push_alert(level, msg)
            except Exception:          # noqa: BLE001
                pass
    del ALERT_HISTORY[:-300]
    try:
        _save_json(ALERT_HISTORY_PATH, ALERT_HISTORY)
    except Exception:              # noqa: BLE001
        pass
DEFAULT_RELEASE = {
    "version": "",
    "lanzou_url": "",
    "lanzou_pwd": "",
    "update_url": "",
    "sha256": "",
    "notes": "",
    "updated_at": "",
}


def _load_json(path, default):
    try:
        d = json.load(open(path, encoding="utf-8"))
        out = dict(default)
        out.update(d)
        return out
    except Exception:                  # noqa: BLE001
        return dict(default)


def _save_json(path, data):
    try:
        json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:                  # noqa: BLE001
        pass


def load_cfg():
    cfg = _load_json(CFG_PATH, DEFAULT_CFG)
    cfg["endpoint"] = os.environ.get("ADMIN_OSS_ENDPOINT") or cfg.get("endpoint")
    cfg["bucket"] = os.environ.get("ADMIN_OSS_BUCKET") or cfg.get("bucket")
    cfg["ak_id"] = os.environ.get("ADMIN_AK_ID") or cfg.get("ak_id")
    cfg["ak_secret"] = os.environ.get("ADMIN_AK_SECRET") or cfg.get("ak_secret")
    try:
        cfg["port"] = int(cfg.get("port") or 8765)
    except Exception:                  # noqa: BLE001
        cfg["port"] = 8765
    return cfg


def save_cfg(cfg):
    safe = dict(cfg or {})
    _save_json(CFG_PATH, safe)


# ---------------------------------------------------------------- OSS 客户端（V1 签名）
class OSS:
    def __init__(self, cfg):
        ep = (cfg.get("endpoint") or "").strip()
        self.bucket = (cfg.get("bucket") or "").strip()
        self.ak = (cfg.get("ak_id") or "").strip()
        self.sk = (cfg.get("ak_secret") or "").strip()
        if ep and not ep.startswith("http"):
            ep = "https://" + ep
        self.ep = ep.rstrip("/")

    def ready(self):
        return bool(self.ep and self.bucket and self.ak and self.sk)

    def _sign(self, verb, key, content_type="", content_md5="", params=None):
        date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
        resource = "/%s/%s" % (self.bucket, key) if key else "/%s/" % self.bucket
        canon = resource
        _SUB = ("acl", "uploads", "location", "cors", "logging", "website",
                "referer", "lifecycle", "delete", "append", "tagging",
                "objectMeta", "uploadId", "partNumber", "security-token",
                "position", "incrementalTaskId", "response-content-type",
                "response-content-disposition", "response-cache-control")
        if params:
            _sub = sorted((k, v) for k, v in params.items() if k in _SUB)
            if _sub:
                canon += "?" + "&".join("%s=%s" % (k, v) for k, v in _sub)
        to_sign = "\n".join([verb, content_md5, content_type, date, canon])
        sig = base64.b64encode(hmac.new(self.sk.encode(), to_sign.encode(),
                                        hashlib.sha1).digest()).decode()
        return date, "OSS %s:%s" % (self.ak, sig)

    def _url(self, key="", params=None):
        ep = self.ep
        scheme, host = (ep.split("://", 1) if "://" in ep else ("https", ep))
        if host.startswith(self.bucket + "."):
            base = "%s://%s" % (scheme, host)
        else:
            base = "%s://%s.%s" % (scheme, self.bucket, host)
        if key:
            base += "/" + key
        if params:
            from urllib.parse import urlencode
            base += "?" + urlencode(params)
        return base

    def list_page(self, prefix, token=None, max_keys=1000):
        params = {"prefix": prefix, "max-keys": str(max_keys), "list-type": "2"}
        if token:
            params["continuation-token"] = token
        date, auth = self._sign("GET", "", params=params)
        req = urllib.request.Request(self._url("", params),
                                     headers={"Date": date, "Authorization": auth})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()

    def get(self, key, timeout=120):
        date, auth = self._sign("GET", key)
        req = urllib.request.Request(self._url(key),
                                     headers={"Date": date, "Authorization": auth})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    def delete(self, key, timeout=60):
        date, auth = self._sign("DELETE", key)
        req = urllib.request.Request(self._url(key), method="DELETE",
                                     headers={"Date": date,
                                              "Authorization": auth})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status


# ---------------------------------------------------------------- 同步
def sync_from_oss(cfg, limit=None):
    oss = OSS(cfg)
    if not oss.ready():
        return 0, "未配置 RAM 只读 AK"
    os.makedirs(LOG_DIR, exist_ok=True)
    idx = _load_json(INDEX_PATH, {})
    token, added = None, 0
    while True:
        try:
            body = oss.list_page("logs/", token)
        except Exception as e:         # noqa: BLE001
            return added, "列举失败: %r" % (str(e)[:160],)
        txt = body.decode("utf-8", "replace")
        keys = re.findall(r"<Key>([^<]+)</Key>", txt)
        sizes = re.findall(r"<Size>(\d+)</Size>", txt)
        token_m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", txt)
        for i, key in enumerate(keys):
            size = int(sizes[i]) if i < len(sizes) else -1
            name = os.path.basename(key)
            if not name.lower().endswith(".zip"):
                continue
            try:
                if name in (cfg.get("del_files") or []):
                    continue
            except Exception:          # noqa: BLE001
                pass
            fp = os.path.join(LOG_DIR, name)
            if os.path.isfile(fp) and idx.get(name) == size:
                continue
            try:
                data = oss.get(key)
                open(fp, "wb").write(data)
                idx[name] = size
                added += 1
            except Exception:          # noqa: BLE001
                continue
            if limit and added >= limit:
                break
        try:
            _save_json(INDEX_PATH, idx)
        except Exception:              # noqa: BLE001
            pass
        if limit and added >= limit:
            break
        if not token_m:
            break
        token = token_m.group(1)
    return added, ""


def _fb_sig_ok(meta):
    """校验客户端反馈签名：uid|version|ts|mid|category|content。"""
    try:
        sig = str(meta.get("sig") or "").upper()
        if not sig:
            return "none"
        fields = ("uid", "version", "ts", "mid", "category", "content")
        msg = "|".join(str(meta.get(k) or "") for k in fields)
        calc = hmac.new(META_SIG_SECRET.encode("utf-8"),
                        msg.encode("utf-8"), hashlib.sha256).hexdigest().upper()
        return "ok" if hmac.compare_digest(calc, sig) else "bad"
    except Exception:                  # noqa: BLE001
        return "bad"


_FB_LOCK = threading.Lock()


def sync_feedback(cfg):
    with _FB_LOCK:
        return _sync_feedback(cfg)


def _sync_feedback(cfg):
    """拉取 OSS feedback/ 前缀的新反馈，登记并返回新增列表。"""
    oss = OSS(cfg)
    if not oss.ready():
        return []
    seen = _load_json_raw(FEEDBACK_SEEN_PATH, [])
    if not isinstance(seen, list):
        seen = []
    seen_set = set(seen)
    items = _load_feedback()
    ids = [int(x.get("id") or 0) for x in items]
    next_id = (max(ids) if ids else 0) + 1
    new_items = []
    try:
        body = oss.list_page("feedback/", max_keys=500)
    except Exception:                  # noqa: BLE001
        return []
    keys = re.findall(r"<Key>([^<]+)</Key>", body.decode("utf-8", "replace"))
    keys = [k for k in keys if k.lower().endswith(".json")]
    for key in keys[:200]:
        if key in seen_set:
            continue
        try:
            meta = json.loads(oss.get(key).decode("utf-8", "replace"))
        except Exception:              # noqa: BLE001
            seen_set.add(key)
            continue
        if not isinstance(meta, dict):
            seen_set.add(key)
            continue
        content = str(meta.get("content") or "").strip()[:2000]
        if not content:
            seen_set.add(key)
            continue
        sig_state = _fb_sig_ok(meta)
        it = {"id": next_id,
              "ts": str(meta.get("ts") or time.strftime("%Y-%m-%d %H:%M:%S")),
              "uid": str(meta.get("uid") or ""),
              "version": str(meta.get("version") or ""),
              "category": str(meta.get("category") or "其他")[:20],
              "content": content,
              "status": "open", "note": "",
              "source": "客户端",
              "sig_state": sig_state,
              "contact": str(meta.get("contact") or "")[:60],
              "mode": str(meta.get("mode") or "")[:10],
              "oss_key": key}
        items.append(it)
        new_items.append(it)
        seen_set.add(key)
        next_id += 1
    if new_items:
        _save_feedback(items)
    try:
        _save_json(FEEDBACK_SEEN_PATH, sorted(seen_set)[-3000:])
    except Exception:                  # noqa: BLE001
        pass
    for it in new_items[:5]:
        try:
            _push_alert("warn", "新反馈 %s / v%s / %s：%s"
                        % (it.get("uid") or "-", it.get("version") or "-",
                           it.get("category") or "-",
                           str(it.get("content") or "")[:80]))
        except Exception:              # noqa: BLE001
            pass
    return new_items


def _push_alert(level, msg):
    """企业微信/通用 webhook 推送告警（失败静默）。"""
    try:
        cfg = load_cfg()
    except Exception:                  # noqa: BLE001
        return False
    url = str(cfg.get("alert_webhook") or "").strip()
    if not url:
        return False
    tpl = str(cfg.get("alert_webhook_tpl") or
              '{"msgtype":"text","text":{"content":"{msg}"}}')
    text = "[%s] %s" % ("严重" if level == "bad" else "注意", msg)
    payload = tpl.replace("{msg}", text.replace("\\", "\\\\")
                          .replace('"', '\\"'))
    try:
        req = urllib.request.Request(url, data=payload.encode("utf-8"),
                                     method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=6) as r:
            return 200 <= getattr(r, "status", 200) < 300
    except Exception:                  # noqa: BLE001
        return False


def _load_json_raw(path, default):
    """读取任意 JSON（支持 list），失败返回 default。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except Exception:                  # noqa: BLE001
        return default


def _load_json_list(path):
    return _load_json_raw(path, [])


def cleanup_logs(cfg=None):
    """本地日志缓存清理：超过 keep_days 天或超过 keep_count 个（按 mtime 保留最新）。
    OSS 上的日志不动，只清理本地缓存与索引。返回删除数量。"""
    cfg = cfg or {}
    try:
        keep_days = int(cfg.get("log_keep_days") or 30)
    except (TypeError, ValueError):
        keep_days = 30
    try:
        keep_count = int(cfg.get("log_keep_count") or 500)
    except (TypeError, ValueError):
        keep_count = 500
    if keep_days <= 0 and keep_count <= 0:
        return 0
    os.makedirs(LOG_DIR, exist_ok=True)
    zips = [os.path.join(LOG_DIR, n) for n in os.listdir(LOG_DIR)
            if n.lower().endswith(".zip")]
    zips.sort(key=lambda x: os.path.getmtime(x), reverse=True)
    now = time.time()
    removed = []
    keep_set = set()
    for i, fp in enumerate(zips):
        drop = False
        if not fp.endswith(os.sep + "updater.log"):
            try:
                age_days = (now - os.path.getmtime(fp)) / 86400.0
            except OSError:
                age_days = 0
            if keep_days > 0 and age_days > keep_days:
                drop = True
            if keep_count > 0 and i >= keep_count:
                drop = True
        if drop:
            removed.append(fp)
        else:
            keep_set.add(os.path.basename(fp))
    for fp in removed:
        try:
            os.remove(fp)
        except OSError:
            pass
    if removed:
        try:
            idx = _load_json(INDEX_PATH, {})
            for fp in removed:
                idx.pop(os.path.basename(fp), None)
            _save_json(INDEX_PATH, idx)
            if os.path.isfile(PARSED_PATH):
                os.remove(PARSED_PATH)
        except Exception:              # noqa: BLE001
            pass
    return len(removed)


# ---------------------------------------------------------------- 解析
_ERR_RE = re.compile(r"Traceback|ModuleNotFoundError|SELFCHECK_FAIL|"
                     r"未捕获|ERROR|FATAL")
_BATTLE_RE = re.compile(r"\[统计\] 战斗耗时 ([\d.]+)s 回合 (\d+) 结果 (\S+)")
_CHAIN_RE = re.compile(r"\[STAT\] 本局记录 进巅峰=([\d.]+)s 匹配=([\d.]+)s 回合=(\d+) 结果=(\S+)")
_TURN_RE = re.compile(
    r"\[(?:BAT|战斗)\] r=(\d+) my=([0-9A-F]+) hp=([0-9/]+) sk=([0-9A-F]+) "
    r"opp=([0-9A-F]+) hp=([0-9/]+)(?: mySp=(\d+) oppSp=(\d+))?")
_PEAK_TIME_RE = re.compile(r"\[STAT\] 进巅峰耗时 ([\d.]+)s")
_MATCH_TIME_RE = re.compile(r"\[STAT\] 匹配耗时 ([\d.]+)s")
_LOGIN_OK_RE = re.compile(r"登录成功|login OK")
_LOGIN_FAIL_RE = re.compile(r"登录失败")
_REASON_RE = re.compile(r"reason['\"]?\s*[:=]\s*(\d+)")
_SETTLE_RE = re.compile(r"2505 回合结算 #\d+ body=([0-9a-fA-F]+)")
_RECONN_RE = re.compile(r"重连")
_UPD_FOUND_RE = re.compile(r"发现新版本")
_UPD_DL_RE = re.compile(r"已下载.*更新|下载更新[^失]")
_UPD_OK_RE = re.compile(r"更新已就绪|即将重启|extract rc=0|restarted")
_UPD_FAIL_RE = re.compile(r"检查更新失败|更新失败|下载失败|下载更新失败|"
                          r"sha256.*(?:不匹配|失败)")
_UPD_LATEST_RE = re.compile(r"已是最新版本")
_PET_INIT_RE = re.compile(r"\[初始化\] ([0-9A-Fa-f]{8}) 种=(\d+)")
_OPP_PETS_RE = re.compile(r"对手宠物 \d+:\s*\[(.*?)\]")
_OPP_SP_RE = re.compile(r"种([0-9A-Fa-f]{4})")
_MY_TEAM_RE = re.compile(r"服务器真实出战 \d+ 只：([0-9A-Fa-f,]+)")
_MODE_RE = re.compile(r"模式：持续连打（(\d)v(\d)）")
_TIME_RE = re.compile(r"^\[(\d\d:\d\d:\d\d)\]")
_UID_RE = re.compile(r"\[U(\d{5,})\]")
_UID2_RE = re.compile(r"uid=(\d{5,})")
_DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")


def _event_type(line):
    if "匹配被拒" in line or "匹配被服务器拒绝" in line:
        return "匹配被拒"
    if "未开战" in line or "服务器未下发开战" in line:
        return "未开战"
    if ("连接已断开" in line or "会话已断开" in line
            or "保活检测到连接断开" in line):
        return "断线"
    if ("本局异常结束" in line or "安全认输" in line
            or "队伍不同步" in line or "本局异常自检" in line):
        return "异常结束"
    if ("超时" in line and ("无回包" in line or "无任何回包" in line)):
        return "长时间无响应"
    if _ERR_RE.search(line):
        return "崩溃/错误"
    return ""


META_SIG_SECRET = "2add10e7dac49e10d8b6f1df64fe8d3e"


def _verify_meta_sig(meta):
    """校验日志包 meta 的 HMAC 签名：返回 'ok' / 'bad' / 'none'。"""
    import hmac as _hmac
    try:
        sig = str(meta.get("sig") or "").strip().upper()
    except Exception:                  # noqa: BLE001
        sig = ""
    if not sig:
        return "none"
    fields = ("uid", "version", "ts", "mid", "install_id", "first_run",
              "invite_code")
    msg = "|".join(str(meta.get(k) or "") for k in fields)
    exp = _hmac.new(META_SIG_SECRET.encode("utf-8"),
                    msg.encode("utf-8"), hashlib.sha256).hexdigest().upper()
    return "ok" if _hmac.compare_digest(sig, exp) else "bad"


def scan_zip(fp, fallback_uid=0):
    """扫描一个日志 zip，返回 {file, battles, events, per_uid}。"""
    out = {"file": {"games": 0, "wins": 0, "losses": 0, "draw": 0,
                    "abnormal": 0, "not_started": 0, "match_reject": 0,
                    "disconnect": 0, "errors": 0, "version": "",
                    "login_ok": 0, "login_fail": 0,
                    "peak_n": 0, "peak_ms": 0.0,
                    "match_n": 0, "match_ms": 0.0,
                    "skill_total": 0, "skill_zero": 0,
                    "timeout": 0, "reconnects": 0,
                    "upd_found": 0, "upd_dl": 0, "upd_ok": 0,
                    "upd_fail": 0, "upd_latest": 0,
                    "invite": "", "date": "",
                    "mid": "", "install_id": "", "first_run": "", "ts": "",
                    "sig_state": "", "sig_short": "",
                    "modes": {}, "rounds": 0, "round_sum": 0,
                    "dur": 0, "dur_sum": 0},
           "battles": [], "events": [], "per_uid": {}}
    uid_hint = fallback_uid
    meta_date = ""
    try:
        with zipfile.ZipFile(fp) as zf:
            for _snm in ("battle_cache.json", "speed_obs.json"):
                try:
                    if _snm in zf.namelist():
                        _so = json.loads(zf.read(_snm).decode("utf-8", "replace"))
                        if isinstance(_so, dict):
                            out["speed_obs"] = _so
                            break
                except Exception:          # noqa: BLE001
                    pass
            try:
                if "risk_events.jsonl" in zf.namelist():
                    _rte = []
                    for _line in zf.read("risk_events.jsonl").decode(
                            "utf-8", "replace").splitlines():
                        _line = _line.strip()
                        if not _line:
                            continue
                        try:
                            _re = json.loads(_line)
                        except Exception:  # noqa: BLE001
                            continue
                        if isinstance(_re, dict):
                            _rte.append(_re)
                    out["risk_events"] = _rte[-1000:]
                if "ai_events.jsonl" in zf.namelist():
                    _te = []
                    for _line in zf.read("ai_events.jsonl").decode(
                            "utf-8", "replace").splitlines():
                        _line = _line.strip()
                        if not _line:
                            continue
                        try:
                            _ev = json.loads(_line)
                        except Exception:      # noqa: BLE001
                            continue
                        if isinstance(_ev, dict):
                            _te.append(_ev)
                    if _te:
                        out["ai_events"] = _te[-500:]
            except Exception:              # noqa: BLE001
                pass
            try:
                if "meta.json" in zf.namelist():
                    meta = json.loads(zf.read("meta.json").decode("utf-8", "replace"))
                    if meta.get("uid"):
                        uid_hint = int(meta["uid"])
                    if meta.get("version"):
                        out["file"]["version"] = str(meta["version"])
                    _inv = str(meta.get("invite_code") or "").strip().upper()[:16]
                    if _inv:
                        out["file"]["invite"] = _inv
                    meta_date = str(meta.get("ts") or "")[:10]
                    out["file"]["date"] = meta_date
                    _fmid = str(meta.get("mid") or "").strip().upper()[:40]
                    if _fmid:
                        out["file"]["mid"] = _fmid
                    _fiid = str(meta.get("install_id") or "").strip()[:32]
                    if _fiid:
                        out["file"]["install_id"] = _fiid
                    _frun = str(meta.get("first_run") or "").strip()[:19]
                    if _frun:
                        out["file"]["first_run"] = _frun
                    _fts = str(meta.get("ts") or "").strip()[:19]
                    if _fts:
                        out["file"]["ts"] = _fts
                    try:
                        out["file"]["sig_state"] = _verify_meta_sig(meta)
                        out["file"]["sig_short"] = str(meta.get("sig") or "")[:16]
                    except Exception:      # noqa: BLE001
                        out["file"]["sig_state"] = "bad"
            except Exception:          # noqa: BLE001
                pass
            for zn in zf.namelist():
                if not zn.lower().endswith((".log", ".txt")):
                    continue
                try:
                    txt = zf.read(zn).decode("utf-8", "replace")
                except Exception:      # noqa: BLE001
                    continue
                dm = _DATE_RE.search(zn)
                date = dm.group(1) if dm else meta_date
                mode = ""
                _pending_reason = None
                _last_peak_ms = 0.0
                _last_match_ms = 0.0
                _pet_sp = {}
                _turns = []
                _last_opp_sp = []
                _last_my_sp = []
                for line in txt.splitlines():
                    tm = _TIME_RE.match(line)
                    ts = ("%s %s" % (date, tm.group(1))) if (date and tm) else ""
                    um = _UID_RE.search(line)
                    if um:
                        uid = int(um.group(1))
                    else:
                        um2 = _UID2_RE.search(line)
                        uid = int(um2.group(1)) if um2 else (uid_hint or 0)
                    # --- P0 链路指标 ---
                    if _LOGIN_OK_RE.search(line):
                        out["file"]["login_ok"] += 1
                    elif _LOGIN_FAIL_RE.search(line):
                        out["file"]["login_fail"] += 1
                    if _RECONN_RE.search(line):
                        out["file"]["reconnects"] += 1
                    if _UPD_FOUND_RE.search(line):
                        out["file"]["upd_found"] += 1
                    if _UPD_DL_RE.search(line):
                        out["file"]["upd_dl"] += 1
                    if _UPD_OK_RE.search(line):
                        out["file"]["upd_ok"] += 1
                    if _UPD_FAIL_RE.search(line):
                        out["file"]["upd_fail"] += 1
                    if _UPD_LATEST_RE.search(line):
                        out["file"]["upd_latest"] += 1
                    pim = _PET_INIT_RE.search(line)
                    if pim:
                        try:
                            _pet_sp[int(pim.group(1), 16)] = int(pim.group(2))
                        except ValueError:
                            pass
                    opm = _OPP_PETS_RE.search(line)
                    if opm:
                        _last_opp_sp = [int(x, 16) for x in
                                        _OPP_SP_RE.findall(opm.group(1))]
                    mym = _MY_TEAM_RE.search(line)
                    if mym:
                        _my_cts = []
                        for _c in mym.group(1).split(","):
                            try:
                                _my_cts.append(int(_c, 16))
                            except ValueError:
                                pass
                        _last_my_sp = [_pet_sp.get(_c, 0) for _c in _my_cts]
                        _last_my_sp = [x for x in _last_my_sp if x]
                    pt = _PEAK_TIME_RE.search(line)
                    if pt:
                        try:
                            _last_peak_ms = float(pt.group(1)) * 1000.0
                        except ValueError:
                            pass
                    mt = _MATCH_TIME_RE.search(line)
                    if mt:
                        try:
                            _last_match_ms = float(mt.group(1)) * 1000.0
                        except ValueError:
                            pass
                    tmm = _TURN_RE.search(line)
                    if tmm:
                        try:
                            _turns.append({
                                "r": int(tmm.group(1)),
                                "my": tmm.group(2),
                                "my_hp": tmm.group(3),
                                "sk": tmm.group(4),
                                "opp": tmm.group(5),
                                "opp_hp": tmm.group(6),
                                "my_sp": int(tmm.group(7) or 0) if tmm.group(7) else 0,
                                "opp_sp": int(tmm.group(8) or 0) if tmm.group(8) else 0})
                        except (TypeError, ValueError):
                            pass
                    if "[战斗] start" in line:
                        _turns = []
                    if "战斗结束" in line:
                        rm = _REASON_RE.search(line)
                        if rm:
                            try:
                                _pending_reason = int(rm.group(1))
                            except ValueError:
                                _pending_reason = None
                    stl = _SETTLE_RE.search(line)
                    if stl:
                        try:
                            _hexb = stl.group(1)
                            _sk = int(_hexb[8:16], 16) if len(_hexb) >= 16 else 0
                            out["file"]["skill_total"] += 1
                            if _sk == 0:
                                out["file"]["skill_zero"] += 1
                            _ua2 = out["per_uid"].setdefault(str(uid) or "0", {
                                "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                                "round_sum": 0, "dur": 0, "dur_sum": 0,
                                "peak_n": 0, "peak_ms": 0.0,
                                "match_n": 0, "match_ms": 0.0,
                                "timeout": 0,
                                "skill_total": 0, "skill_zero": 0,
                                "modes": {}})
                            _ua2["skill_total"] = _ua2.get("skill_total", 0) + 1
                            if _sk == 0:
                                _ua2["skill_zero"] = _ua2.get("skill_zero", 0) + 1
                        except Exception:      # noqa: BLE001
                            pass
                    ch = _CHAIN_RE.search(line)
                    if ch:
                        try:
                            out["file"]["peak_n"] += 1
                            out["file"]["match_n"] += 1
                            out["file"]["peak_ms"] += _last_peak_ms
                            out["file"]["match_ms"] += _last_match_ms
                        except Exception:      # noqa: BLE001
                            pass
                    mm = _MODE_RE.search(line)
                    if mm:
                        mode = "%sv%s" % (mm.group(1), mm.group(2))
                        continue
                    bm = _BATTLE_RE.search(line)
                    if bm:
                        try:
                            dur = float(bm.group(1))
                            rounds = int(bm.group(2))
                        except ValueError:
                            dur, rounds = 0.0, 0
                        res = bm.group(3)
                        won = "胜" in res
                        lost = "负" in res
                        rec = {"uid": uid, "ts": ts, "mode": mode,
                               "rounds": rounds, "dur": round(dur, 1),
                               "result": res, "won": won,
                               "reason": _pending_reason,
                               "peak_ms": _last_peak_ms,
                               "match_ms": _last_match_ms,
                               "my_species": list(_last_my_sp),
                               "opp_species": list(_last_opp_sp),
                               "turns": _turns[:60],
                               "version": out["file"].get("version") or ""}
                        out["battles"].append(rec)
                        _turns = []
                        if _pending_reason == 2:
                            out["file"]["timeout"] += 1
                        f = out["file"]
                        f["games"] += 1
                        f["wins"] += 1 if won else 0
                        f["losses"] += 1 if lost else 0
                        f["draw"] += 0 if (won or lost) else 1
                        f["rounds"] += 1
                        f["round_sum"] += rounds
                        f["dur"] += 1
                        f["dur_sum"] += dur
                        if mode:
                            f["modes"][mode] = f["modes"].get(mode, 0) + 1
                        ua = out["per_uid"].setdefault(str(uid) or "0", {
                            "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                            "round_sum": 0, "dur": 0, "dur_sum": 0,
                            "peak_n": 0, "peak_ms": 0.0,
                            "match_n": 0, "match_ms": 0.0,
                            "timeout": 0,
                            "skill_total": 0, "skill_zero": 0,
                            "modes": {}})
                        ua["games"] += 1
                        ua["wins"] += 1 if won else 0
                        ua["losses"] += 1 if lost else 0
                        ua["rounds"] += 1
                        ua["round_sum"] += rounds
                        ua["dur"] += 1
                        ua["dur_sum"] += dur
                        ua["peak_n"] += 1
                        ua["peak_ms"] += _last_peak_ms
                        ua["match_n"] += 1
                        ua["match_ms"] += _last_match_ms
                        if _pending_reason == 2:
                            ua["timeout"] = ua.get("timeout", 0) + 1
                        if mode:
                            ua["modes"][mode] = ua["modes"].get(mode, 0) + 1
                        continue
                    et = _event_type(line)
                    if et:
                        out["events"].append({"uid": uid, "ts": ts,
                                              "type": et,
                                              "version": out["file"].get("version") or "",
                                              "line": line.strip()[:300]})
                        f = out["file"]
                        if et == "匹配被拒":
                            f["match_reject"] += 1
                        elif et == "未开战":
                            f["not_started"] += 1
                        elif et == "断线":
                            f["disconnect"] += 1
                        elif et == "异常结束":
                            f["abnormal"] += 1
                        elif et == "崩溃/错误":
                            f["errors"] += 1
                        ua = out["per_uid"].setdefault(str(uid) or "0", {
                            "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                            "round_sum": 0, "dur": 0, "dur_sum": 0,
                            "peak_n": 0, "peak_ms": 0.0,
                            "match_n": 0, "match_ms": 0.0,
                            "timeout": 0,
                            "skill_total": 0, "skill_zero": 0,
                            "modes": {}})
                        _key = {"匹配被拒": "abn_rej", "未开战": "abn_not",
                                "断线": "abn_dis", "异常结束": "abn_end",
                                "崩溃/错误": "errors"}.get(et)
                        if _key:
                            ua[_key] = ua.get(_key, 0) + 1
    except Exception:                  # noqa: BLE001
        return None
    # v1.9.8: 同一包的 session_ 与 gui_ 日志会重复记录同一局/同一事件；
    # 先按业务键去重，再重算单包与单账号的局数/胜负/异常，避免统计翻倍。
    try:
        _seen_b = set()
        _uniq_b = []
        for _b in out.get("battles") or []:
            _k = (str(_b.get("uid")), str(_b.get("ts")), int(_b.get("rounds") or 0),
                  str(_b.get("result")), str(_b.get("mode")))
            if _k in _seen_b:
                continue
            _seen_b.add(_k)
            _uniq_b.append(_b)
        out["battles"] = _uniq_b
        _f = out["file"]
        for _k in ("games", "wins", "losses", "draw", "rounds", "round_sum",
                   "dur", "dur_sum", "timeout"):
            _f[_k] = 0
        _f["modes"] = {}
        for _u in (out.get("per_uid") or {}).values():
            for _k in ("games", "wins", "losses", "rounds", "round_sum",
                       "dur", "dur_sum", "timeout"):
                _u[_k] = 0
            _u["modes"] = {}
        for _b in _uniq_b:
            _won = bool(_b.get("won"))
            _lost = not _won and ("负" in str(_b.get("result") or ""))
            _f["games"] += 1
            _f["wins"] += 1 if _won else 0
            _f["losses"] += 1 if _lost else 0
            _f["draw"] += 0 if (_won or _lost) else 1
            _f["rounds"] += 1
            _f["round_sum"] += int(_b.get("rounds") or 0)
            _f["dur"] += 1
            _f["dur_sum"] += float(_b.get("dur") or 0)
            if _b.get("reason") == 2:
                _f["timeout"] += 1
            _m = str(_b.get("mode") or "")
            if _m:
                _f["modes"][_m] = _f["modes"].get(_m, 0) + 1
            _ua = (out.get("per_uid") or {}).setdefault(str(_b.get("uid") or "0"), {
                "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                "round_sum": 0, "dur": 0, "dur_sum": 0, "peak_n": 0,
                "peak_ms": 0.0, "match_n": 0, "match_ms": 0.0, "timeout": 0,
                "skill_total": 0, "skill_zero": 0, "modes": {}})
            _ua["games"] += 1
            _ua["wins"] += 1 if _won else 0
            _ua["losses"] += 1 if _lost else 0
            _ua["rounds"] += 1
            _ua["round_sum"] += int(_b.get("rounds") or 0)
            _ua["dur"] += 1
            _ua["dur_sum"] += float(_b.get("dur") or 0)
            if _b.get("reason") == 2:
                _ua["timeout"] = _ua.get("timeout", 0) + 1
            if _m:
                _ua["modes"][_m] = _ua["modes"].get(_m, 0) + 1
        _seen_e = set()
        _uniq_e = []
        for _e in out.get("events") or []:
            _k = (str(_e.get("uid")), str(_e.get("ts")), str(_e.get("type")))
            if _k in _seen_e:
                continue
            _seen_e.add(_k)
            _uniq_e.append(_e)
        out["events"] = _uniq_e
        for _k in ("abnormal", "not_started", "match_reject", "disconnect", "errors"):
            _f[_k] = 0
        for _u in (out.get("per_uid") or {}).values():
            for _k in ("abn_end", "abn_not", "abn_rej", "abn_dis", "errors"):
                _u[_k] = 0
        _emap = {"异常结束": "abnormal", "未开战": "not_started",
                 "匹配被拒": "match_reject", "断线": "disconnect",
                 "崩溃/错误": "errors"}
        _umap = {"异常结束": "abn_end", "未开战": "abn_not",
                 "匹配被拒": "abn_rej", "断线": "abn_dis",
                 "崩溃/错误": "errors"}
        for _e in _uniq_e:
            _fk = _emap.get(str(_e.get("type") or ""))
            if _fk:
                _f[_fk] = _f.get(_fk, 0) + 1
            _uk = _umap.get(str(_e.get("type") or ""))
            if _uk:
                _ua = (out.get("per_uid") or {}).setdefault(str(_e.get("uid") or "0"), {
                    "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                    "round_sum": 0, "dur": 0, "dur_sum": 0, "peak_n": 0,
                    "peak_ms": 0.0, "match_n": 0, "match_ms": 0.0, "timeout": 0,
                    "skill_total": 0, "skill_zero": 0, "modes": {}})
                _ua[_uk] = _ua.get(_uk, 0) + 1
    except Exception:                  # noqa: BLE001
        pass
    try:
        out["file"]["uids"] = [str(x) for x in (out["per_uid"] or {}).keys()]
    except Exception:                  # noqa: BLE001
        out["file"]["uids"] = []
    return out


def parse_cache():
    os.makedirs(CACHE_DIR, exist_ok=True)
    state = _load_json(PARSED_PATH, {"files": {}, "accounts": {}})
    if state.get("schema") != 17:
        state = {"files": {}, "accounts": {}}
    files, accounts = state.get("files") or {}, state.get("accounts") or {}
    battles = state.get("battles") or []
    events = state.get("events") or []
    old_battle_keys = set((b.get("uid"), b.get("ts"), b.get("rounds"),
                           b.get("result")) for b in battles)
    old_event_keys = set((e.get("uid"), e.get("ts"), e.get("type")) for e in events)
    seen_sig = set()
    _zips = sorted(glob.glob(os.path.join(LOG_DIR, "*.zip")))
    try:
        _dirsig = "|".join("%s:%d:%d" % (os.path.basename(x),
                                         os.path.getsize(x),
                                         int(os.path.getmtime(x)))
                          for x in _zips)
    except OSError:
        _dirsig = ""
    if (state.get("dirsig") == _dirsig and _dirsig
            and not any(f not in state.get("files", {})
                        for f in [os.path.basename(x) for x in _zips])):
        state["last_sync"] = time.strftime("%Y-%m-%d %H:%M:%S")
        state["ts"] = time.time()
        try:
            _save_json(PARSED_PATH, state)
        except Exception:              # noqa: BLE001
            pass
        return state
    for fp in _zips:
        name = os.path.basename(fp)
        try:
            with zipfile.ZipFile(fp) as _zf:
                members = sorted((i.filename, i.file_size) for i in _zf.infolist()
                                 if not i.filename.endswith("meta.json"))
            sha = hashlib.sha1(repr(members).encode()).hexdigest()
        except Exception:              # noqa: BLE001
            continue
        if sha in seen_sig:
            continue
        seen_sig.add(sha)
        sig = "%s_%d" % (sha, os.path.getsize(fp))
        if files.get(name, {}).get("sig") == sig:
            continue
        uid_hint = 0
        mm = re.match(r"(\d{5,})_", name)
        if mm:
            uid_hint = int(mm.group(1))
        one = scan_zip(fp, uid_hint)
        if not one:
            continue
        try:
            if one.get("speed_obs"):
                _merge_speed_obs(one["speed_obs"])
        except Exception:                  # noqa: BLE001
            pass
        try:
            if one.get("ai_events"):
                _merge_ai_events(one["ai_events"])
        except Exception:                  # noqa: BLE001
            pass
        try:
            if one.get("risk_events"):
                _merge_risk_events(one["risk_events"])
        except Exception:                  # noqa: BLE001
            pass
        one["file"]["sig"] = sig
        one["file"]["sha"] = sha
        one["file"]["uid"] = uid_hint
        if not one["file"].get("date"):
            _dm = re.search(r"(20\d{2})(\d{2})(\d{2})_", name)
            if _dm:
                one["file"]["date"] = "%s-%s-%s" % _dm.groups()
        one["file"]["battles"] = one["battles"]
        one["file"]["events"] = one["events"]
        files[name] = one["file"]
        for b in one["battles"]:
            key = (b["uid"], b["ts"], b["rounds"], b["result"])
            if key not in old_battle_keys:
                battles.append(b)
                old_battle_keys.add(key)
        for e in one["events"]:
            key = (e["uid"], e["ts"], e["type"])
            if key not in old_event_keys:
                events.append(e)
                old_event_keys.add(key)
        for uid, agg in one["per_uid"].items():
            acc = accounts.setdefault(uid, {
                "uid": uid, "games": 0, "wins": 0, "losses": 0,
                "abnormal": 0, "not_started": 0, "match_reject": 0,
                "disconnect": 0, "errors": 0, "version": "",
                "files": 0, "last": "", "first": "",
                "invite": "", "mid": "", "mids": [], "install_id": "",
                "first_ts": "", "modes": {}})
            _finv = str(one["file"].get("invite") or "").strip().upper()[:16]
            if _finv and not acc.get("invite"):
                acc["invite"] = _finv
                acc["invite_since"] = str(one["file"].get("ts") or "")
            _fdate = str(one["file"].get("date") or "")[:10]
            if _fdate and (not acc.get("first") or _fdate < acc["first"]):
                acc["first"] = _fdate
            _fmid = str(one["file"].get("mid") or "").strip().upper()
            if _fmid:
                if not acc.get("mid"):
                    acc["mid"] = _fmid
                try:
                    if _fmid not in (acc.get("mids") or []):
                        acc.setdefault("mids", []).append(_fmid)
                except Exception:      # noqa: BLE001
                    pass
            _fiid = str(one["file"].get("install_id") or "").strip()
            if _fiid and not acc.get("install_id"):
                acc["install_id"] = _fiid
            _fts = str(one["file"].get("ts") or one["file"].get("date") or "")
            if _fts and (not acc.get("first_ts") or _fts < acc["first_ts"]):
                acc["first_ts"] = _fts
            for k in ("games", "wins", "losses", "rounds", "round_sum",
                      "dur", "dur_sum", "peak_n", "peak_ms",
                      "match_n", "match_ms", "timeout",
                      "skill_total", "skill_zero", "reconnects",
                      "login_ok", "login_fail",
                      "upd_found", "upd_dl", "upd_ok", "upd_fail",
                      "upd_latest"):
                if k in agg:
                    acc[k] = acc.get(k, 0) + agg[k]
            for _k, _f in (("abn_end", "abnormal"), ("abn_not", "not_started"),
                           ("abn_rej", "match_reject"), ("abn_dis", "disconnect"),
                           ("errors", "errors")):
                if agg.get(_k):
                    acc[_f] = acc.get(_f, 0) + agg[_k]
            acc["files"] = acc.get("files", 0) + 1
            if one["file"].get("version"):
                acc["version"] = one["file"]["version"]
            acc["last"] = time.strftime("%Y-%m-%d %H:%M")
            for mk, mv in (agg.get("modes") or {}).items():
                acc["modes"][mk] = acc["modes"].get(mk, 0) + mv
    battles.sort(key=lambda b: b.get("ts") or "", reverse=True)
    battles = battles[:20000]
    events.sort(key=lambda e: e.get("ts") or "", reverse=True)
    events = events[:20000]
    # 去重：同一局在 gui/session 日志里时间可能相差 1~2 秒
    try:
        from datetime import datetime as _dt

        def _ts_epoch(_s):
            try:
                return _dt.strptime(str(_s), "%Y-%m-%d %H:%M:%S").timestamp()
            except Exception:              # noqa: BLE001
                return 0.0

        _uniq = []
        _recent = {}
        for _b in sorted(battles, key=lambda x: str(x.get("ts") or "")):
            _u = str(_b.get("uid") or "0")
            _t = _ts_epoch(_b.get("ts"))
            _r = _b.get("rounds")
            _res = _b.get("result")
            try:
                _dur = float(_b.get("dur") or 0)
            except Exception:              # noqa: BLE001
                _dur = 0.0
            _dup = False
            for _prev in (_recent.get(_u) or [])[-8:]:
                if (abs(_prev[0] - _t) <= 3.0 and _prev[1] == _r
                        and _prev[2] == _res and abs(_prev[3] - _dur) <= 3.0):
                    _dup = True
                    break
            if _dup:
                continue
            _recent.setdefault(_u, []).append((_t, _r, _res, _dur))
            _uniq.append(_b)
        battles = _uniq
    except Exception:                      # noqa: BLE001
        pass
    # ---- 统计口径修复：账号指标按去重后的 battles/events 重算 ----
    try:
        _stats = {}
        for b in battles:
            _u = str(b.get("uid") or "0")
            _r = _stats.setdefault(_u, {
                "games": 0, "wins": 0, "losses": 0, "rounds": 0,
                "round_sum": 0, "dur": 0, "dur_sum": 0.0,
                "peak_n": 0, "peak_ms": 0.0, "match_n": 0, "match_ms": 0.0,
                "timeout": 0, "modes": {}, "last": "", "version": "", "vts": ""})
            _r["games"] += 1
            _r["rounds"] += 1
            _res = b.get("result")
            if _res == "胜":
                _r["wins"] += 1
            elif _res == "负":
                _r["losses"] += 1
            try:
                _r["round_sum"] += int(b.get("rounds") or 0)
            except Exception:              # noqa: BLE001
                pass
            try:
                _r["dur_sum"] += float(b.get("dur") or 0)
            except Exception:              # noqa: BLE001
                pass
            _r["dur"] += 1
            try:
                if int(b.get("reason") or 0) == 2:
                    _r["timeout"] += 1
            except Exception:              # noqa: BLE001
                pass
            try:
                _r["peak_n"] += 1
                _r["peak_ms"] += float(b.get("peak_ms") or 0)
                _r["match_n"] += 1
                _r["match_ms"] += float(b.get("match_ms") or 0)
            except Exception:              # noqa: BLE001
                pass
            _m = str(b.get("mode") or "")
            if _m:
                _r["modes"][_m] = _r["modes"].get(_m, 0) + 1
            _ts = str(b.get("ts") or "")
            if _ts > _r["last"]:
                _r["last"] = _ts
            _v = str(b.get("version") or "")
            if _v and _ts >= _r["vts"]:
                _r["version"] = _v
                _r["vts"] = _ts
        _evmap = {"匹配被拒": "match_reject", "未开战": "not_started",
                  "断线": "disconnect", "异常结束": "abnormal",
                  "崩溃/错误": "errors"}
        _ev = {}
        for e in events:
            _u = str(e.get("uid") or "0")
            _bucket = _ev.setdefault(_u, {})
            _t = _evmap.get(e.get("type") or "")
            if _t:
                _bucket[_t] = _bucket.get(_t, 0) + 1
            _ts = str(e.get("ts") or "")
            if _ts:
                _st = _stats.setdefault(_u, {"last": ""})
                if _ts > (_st.get("last") or ""):
                    _st["last"] = _ts
        _files_by_uid = {}
        _sig_by_uid = {}
        for _fr in files.values():
            _st = str(_fr.get("sig_state") or "none")
            for _u in (_fr.get("uids") or []):
                _u = str(_u)
                _files_by_uid[_u] = _files_by_uid.get(_u, 0) + 1
                _sg = _sig_by_uid.setdefault(_u, {"ok": 0, "bad": 0, "none": 0})
                if _st == "ok":
                    _sg["ok"] += 1
                elif _st == "bad":
                    _sg["bad"] += 1
                else:
                    _sg["none"] += 1
        _zero = ("games", "wins", "losses", "rounds", "round_sum",
                 "dur", "dur_sum", "peak_n", "peak_ms", "match_n",
                 "match_ms", "timeout")
        for uid, acc in accounts.items():
            _u = str(uid)
            _r = _stats.get(_u)
            if _r:
                for _k in _zero:
                    acc[_k] = _r.get(_k, 0)
                acc["modes"] = dict(_r.get("modes") or {})
                if _r.get("last"):
                    acc["last"] = _r["last"][:16]
                if _r.get("version"):
                    acc["version"] = _r["version"]
            else:
                for _k in _zero:
                    acc[_k] = 0
                acc["modes"] = {}
            for _k in ("abnormal", "not_started", "match_reject",
                       "disconnect", "errors"):
                acc[_k] = (_ev.get(_u) or {}).get(_k, 0)
            if _u in _files_by_uid:
                acc["files"] = _files_by_uid[_u]
            _sg = _sig_by_uid.get(_u) or {"ok": 0, "bad": 0, "none": 0}
            acc["sig_ok_n"] = _sg["ok"]
            acc["sig_bad_n"] = _sg["bad"]
            acc["sig_none_n"] = _sg["none"]
    except Exception:                      # noqa: BLE001
        pass
    out = {"schema": 17, "files": files, "accounts": accounts, "battles": battles,
           "events": events, "ts": time.time(),
           "dirsig": _dirsig,
           "last_sync": time.strftime("%Y-%m-%d %H:%M:%S")}
    _save_json(PARSED_PATH, out)
    return out


# ---------------------------------------------------------------- 页面公共


def _pct(a, b):
    return "%.0f%%" % (100.0 * a / b) if b else "-"


_CHART_SEQ = [0]


def _version_metrics(data):
    vm = {}
    for b in data.get("battles") or []:
        v = b.get("version") or "未知"
        it = vm.setdefault(v, {"games": 0, "wins": 0, "rounds": 0, "dur": 0.0})
        it["games"] += 1
        it["wins"] += 1 if b.get("won") else 0
        it["rounds"] += b.get("rounds") or 0
        it["dur"] += b.get("dur") or 0
    return vm


def _cfg_token():
    try:
        return str((Handler.cfg or {}).get("admin_token") or "").strip()
    except Exception:                  # noqa: BLE001
        return ""


USERS_PATH = os.path.join(WORK, "admin_users.json")
USERS_DEFAULT = {"enabled": False, "secret": "", "users": []}
USER_ROLES = ("admin", "viewer")


def _load_users():
    d = _load_json(USERS_PATH, dict(USERS_DEFAULT))
    if not isinstance(d, dict):
        d = dict(USERS_DEFAULT)
    if not isinstance(d.get("users"), list):
        d["users"] = []
    if not d.get("secret"):
        d["secret"] = hashlib.sha256(os.urandom(24)).hexdigest()[:32]
        try:
            _save_json(USERS_PATH, d)
        except Exception:              # noqa: BLE001
            pass
    return d


def _save_users(d):
    _save_json(USERS_PATH, d)


def _users_enabled():
    try:
        return bool(_load_users().get("enabled"))
    except Exception:                  # noqa: BLE001
        return False


def _hash_pw(salt, pw):
    return hashlib.sha256(("%s:%s" % (salt, pw)).encode("utf-8")).hexdigest()


def _find_user(d, name):
    for u in (d.get("users") or []):
        if str(u.get("user") or "") == str(name or ""):
            return u
    return None


def _verify_user(name, pw):
    d = _load_users()
    u = _find_user(d, name)
    if not u:
        return None
    try:
        if _hash_pw(str(u.get("salt") or ""), str(pw or "")) == u.get("pw"):
            return {"name": u.get("user"), "role": u.get("role") or "viewer"}
    except Exception:                  # noqa: BLE001
        pass
    return None


def _session_secret():
    try:
        return str(_load_users().get("secret") or "")
    except Exception:                  # noqa: BLE001
        return ""


def _make_session(name, role, ttl=7 * 86400):
    payload = base64.b64encode(json.dumps(
        {"name": name, "role": role, "exp": int(time.time()) + ttl},
        ensure_ascii=False).encode("utf-8")).decode("ascii")
    sig = hmac.new(_session_secret().encode("utf-8"), payload.encode("ascii"),
                   hashlib.sha256).hexdigest()[:32]
    return payload + "." + sig


def _parse_session(cookie):
    try:
        m = re.search(r"dsh_user=([^;]+)", cookie or "")
        if not m:
            return None
        payload, sig = m.group(1).rsplit(".", 1)
        calc = hmac.new(_session_secret().encode("utf-8"),
                        payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(calc, sig):
            return None
        d = json.loads(base64.b64decode(payload).decode("utf-8"))
        if int(d.get("exp") or 0) < int(time.time()):
            return None
        return d
    except Exception:                  # noqa: BLE001
        return None


def _alerts(data):
    """首页/看板告警条数据。"""
    msgs = []
    try:
        _cfg = load_cfg()
    except Exception:              # noqa: BLE001
        _cfg = {}
    try:
        _sync_min = int(_cfg.get("alert_sync_min") or 30)
    except Exception:              # noqa: BLE001
        _sync_min = 30
    try:
        _rej_lim = int(_cfg.get("alert_reject") or 5)
    except Exception:              # noqa: BLE001
        _rej_lim = 5
    last = str(data.get("last_sync") or "")
    try:
        lt = time.mktime(time.strptime(last, "%Y-%m-%d %H:%M:%S"))
        if time.time() - lt > _sync_min * 60:
            msgs.append(("warn", "后台数据超过 30 分钟未同步，点侧栏「立即同步」。"))
    except Exception:                  # noqa: BLE001
        pass
    accs = list((data.get("accounts") or {}).values())
    files = data.get("files") or {}
    if not files:
        msgs.append(("warn", "还没有收到日志包：群友打一局或退出登录后会自动上传。"))
    bad = [a for a in accs if (a.get("games") or 0) and
           (a.get("abnormal") or 0) > (a.get("games") or 0)]
    if bad:
        msgs.append(("bad", "有 %d 个账号异常次数高于对局数，建议看「异常」页。"
                     % len(bad)))
    rej = sum(a.get("match_reject") or 0 for a in accs)
    if rej >= _rej_lim:
        msgs.append(("warn", "匹配被拒累计 %d 次：注意账号临时限制或非开放时段。" % rej))
    try:
        _rel = _load_json(RELEASE_PATH, {}) or {}
        _latest = str(_rel.get("version") or "").strip()
        _accv = [a for a in accs if a.get("version")]
        if _latest and _accv:
            _cov = 100.0 * sum(1 for a in _accv
                               if a.get("version") == _latest) / len(_accv)
            if _cov < 80:
                msgs.append(("warn", "最新版本 v%s 覆盖率仅 %.0f%%，建议提醒群友升级。"
                             % (_latest, _cov)))
    except Exception:              # noqa: BLE001
        pass
    return msgs


def _safe_pct(a, b):
    return (100.0 * a / b) if b else 0.0


def _metrics_core(data):
    """核心监控指标汇总。"""
    battles = data.get("battles") or []
    events = data.get("events") or []
    accs_all = list((data.get("accounts") or {}).values())
    # 指标只统计「有对局」的账号（排除历史测试/被封账号的空跑记录）
    accs = [a for a in accs_all if (a.get("games") or 0) > 0]
    total = len(battles)
    wins = sum(1 for b in battles if b.get("won"))
    dur = sum(float(b.get("dur") or 0) for b in battles)
    rounds = sum(int(b.get("rounds") or 0) for b in battles)
    # 账号维度异常
    abn = sum(a.get("abnormal") or 0 for a in accs)
    not_start = sum(a.get("not_started") or 0 for a in accs)
    reject = sum(a.get("match_reject") or 0 for a in accs)
    disc = sum(a.get("disconnect") or 0 for a in accs)
    errors = sum(a.get("errors") or 0 for a in accs)
    games = sum(a.get("games") or 0 for a in accs)
    modes = {}
    for b in battles:
        m = b.get("mode") or "未知"
        it = modes.setdefault(m, {"n": 0, "wins": 0, "dur": 0.0, "rounds": 0})
        it["n"] += 1
        it["wins"] += 1 if b.get("won") else 0
        it["dur"] += float(b.get("dur") or 0)
        it["rounds"] += int(b.get("rounds") or 0)
    byday = {}
    for b in battles:
        d = (b.get("ts") or "")[:10] or "-"
        it = byday.setdefault(d, {"n": 0, "wins": 0, "dur": 0.0, "rounds": 0,
                                  "abn": 0, "rej": 0})
        it["n"] += 1
        it["wins"] += 1 if b.get("won") else 0
        it["dur"] += float(b.get("dur") or 0)
        it["rounds"] += int(b.get("rounds") or 0)
    for e in events:
        d = (e.get("ts") or "")[:10] or "-"
        it = byday.setdefault(d, {"n": 0, "wins": 0, "dur": 0.0, "rounds": 0,
                                  "abn": 0, "rej": 0})
        t = e.get("type") or ""
        if "匹配" in t:
            it["rej"] += 1
        else:
            it["abn"] += 1
    etype = {}
    for e in events:
        t = e.get("type") or "其他"
        etype[t] = etype.get(t, 0) + 1
    dur_buckets = [("0-30s", 0, 30), ("30-60s", 30, 60), ("1-2m", 60, 120),
                   ("2-3m", 120, 180), ("3-5m", 180, 300), (">5m", 300, 10 ** 9)]
    dbuck = []
    for label, lo, hi in dur_buckets:
        n = sum(1 for b in battles if lo <= float(b.get("dur") or 0) < hi)
        dbuck.append((label, n))
    return {"total": total, "wins": wins, "dur": dur, "rounds": rounds,
            "abn": abn, "not_start": not_start, "reject": reject,
            "disc": disc, "errors": errors, "games": games,
            "modes": modes, "byday": byday, "etype": etype, "dbuck": dbuck}


def _chain_metrics(data):
    accs = list((data.get("accounts") or {}).values())
    keys = ("login_ok", "login_fail", "peak_n", "peak_ms",
            "match_n", "match_ms", "timeout", "skill_total", "skill_zero",
            "reconnects")
    out = {k: 0.0 for k in keys}
    for a in accs:
        for k in keys:
            try:
                out[k] += float(a.get(k) or 0)
            except (TypeError, ValueError):
                pass
    games = sum(a.get("games") or 0 for a in accs)
    out["games"] = games
    out["login_rate"] = (100.0 * out["login_ok"] / (out["login_ok"] + out["login_fail"])
                         if (out["login_ok"] + out["login_fail"]) else 0.0)
    out["peak_avg_ms"] = (out["peak_ms"] / out["peak_n"]) if out["peak_n"] else 0.0
    out["match_avg_ms"] = (out["match_ms"] / out["match_n"]) if out["match_n"] else 0.0
    out["timeout_rate"] = (100.0 * out["timeout"] / games) if games else 0.0
    out["skill_rate"] = (100.0 * (out["skill_total"] - out["skill_zero"])
                         / out["skill_total"]) if out["skill_total"] else 0.0
    out["match_rate"] = 0.0
    return out


def _merge_speed_obs(obs):
    """合并某个客户端上传的 speed_obs.json（取最紧的速度区间）。"""
    if not isinstance(obs, dict):
        return 0
    try:
        cur = _load_json_raw(SPEED_PATH, {})
    except Exception:                  # noqa: BLE001
        cur = {}
    if not isinstance(cur, dict):
        cur = {}
    n = 0
    for sp, rec in obs.items():
        try:
            sid = int(sp)
        except (TypeError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        lo, hi = rec.get("lo"), rec.get("hi")
        cnt = int(rec.get("n") or 0)
        if lo is None and hi is None:
            continue
        item = cur.setdefault(str(sid), {"lo": None, "hi": None, "n": 0})
        # v1.4.8：合并原始速度样本（比区间求交更稳，兼容不同配置）
        try:
            _sin = rec.get("samples")
            if isinstance(_sin, list):
                _got = item.get("samples")
                if not isinstance(_got, list):
                    _got = []
                _seen = {tuple(x[:2]) for x in _got
                         if isinstance(x, list) and len(x) >= 2}
                for _smp in _sin[-200:]:
                    try:
                        _pair = [int(_smp[0]), 1 if int(_smp[1]) else 0]
                    except Exception:          # noqa: BLE001
                        continue
                    _k = tuple(_pair)
                    if _k not in _seen:
                        _got.append(_pair)
                        _seen.add(_k)
                item["samples"] = _got[-400:]
                item["n"] = max(int(item.get("n") or 0), len(item["samples"]))
        except Exception:                      # noqa: BLE001
            pass
        try:
            if lo is not None:
                lo = int(lo)
                item["lo"] = lo if item.get("lo") is None else max(int(item["lo"]), lo)
            if hi is not None:
                hi = int(hi)
                item["hi"] = hi if item.get("hi") is None else min(int(item["hi"]), hi)
        except (TypeError, ValueError):
            continue
        item["n"] = int(item.get("n") or 0) + cnt
        n += 1
    if n:
        _save_json(SPEED_PATH, cur)
    return n


def _merge_risk_events(events):
    """合并结构化风控事件（risk_events.jsonl），保留最近 20000 条。"""
    if not isinstance(events, list):
        return 0
    d = _load_json(RISK_EVENTS_PATH, {})
    if not isinstance(d, dict):
        d = {}
    arr = d.get("events")
    if not isinstance(arr, list):
        arr = []
    keys = set()
    for e in arr[-20000:]:
        if isinstance(e, dict):
            keys.add((e.get("ts_ms"), e.get("uid"), e.get("kind"),
                      e.get("session"), e.get("pid")))
    added = 0
    for e in events:
        if not isinstance(e, dict):
            continue
        key = (e.get("ts_ms"), e.get("uid"), e.get("kind"),
               e.get("session"), e.get("pid"))
        if key in keys:
            continue
        keys.add(key)
        arr.append(e)
        added += 1
    d["events"] = arr[-20000:]
    d["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        _save_json(RISK_EVENTS_PATH, d)
    except Exception:              # noqa: BLE001
        pass
    return added


def _merge_ai_events(events):
    """合并客户端 AI 决策遥测（ai_events.jsonl，每局一条）。"""
    if not isinstance(events, list):
        return 0
    cur = _load_json_raw(AI_PATH, {})
    if not isinstance(cur, dict):
        cur = {}
    arr = cur.get("events")
    if not isinstance(arr, list):
        arr = []
    seen = set()
    for e in arr:
        if isinstance(e, dict):
            seen.add((str(e.get("uid")), str(e.get("ts"))))
    n = 0
    for e in events:
        if not isinstance(e, dict):
            continue
        k = (str(e.get("uid")), str(e.get("ts")))
        if k in seen:
            continue
        arr.append(e)
        seen.add(k)
        n += 1
    if n:
        cur = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
               "events": arr[-4000:]}
        _save_json(AI_PATH, cur)
    return n


def _load_feedback():
    try:
        d = json.load(open(FEEDBACK_PATH, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:                  # noqa: BLE001
        return []


def _save_feedback(items):
    _save_json(FEEDBACK_PATH, items[-2000:])


def _load_batches():
    try:
        d = json.load(open(BATCH_PATH, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:                  # noqa: BLE001
        return []


def _save_batches(items):
    try:
        _save_json(BATCH_PATH, items)
    except Exception:                  # noqa: BLE001
        pass


def _batch_progress(data, it):
    """计算批次进度：版本匹配账号、目标内完成数、对局/日志/异常。"""
    ver = str(it.get("version") or "").lstrip("vV")
    started = str(it.get("started") or "")
    goal = int(it.get("goal") or 0)
    accs = [a for a in (data.get("accounts") or {}).values()
            if str(a.get("version") or "") == ver]
    active = [a for a in accs if (a.get("games") or 0) > 0]
    games = sum(a.get("games") or 0 for a in active)
    wins = sum(a.get("wins") or 0 for a in active)
    abn = sum((a.get("abnormal") or 0) + (a.get("match_reject") or 0)
              + (a.get("disconnect") or 0) for a in active)
    logs = 0
    for fn in (data.get("files") or {}):
        m = re.search(r"_(\d{8})_(\d{6})", fn)
        if not m:
            continue
        ts = "%s-%s-%s %s:%s:%s" % (m.group(1)[:4], m.group(1)[4:6],
                                    m.group(1)[6:8], m.group(2)[:2],
                                    m.group(2)[2:4], m.group(2)[4:6])
        if not started or ts >= started:
            logs += 1
    return {"accs": len(accs), "active": len(active), "goal": goal,
            "games": games, "wins": wins, "abn": abn, "logs": logs,
            "rate": _pct(wins, games) if games else "-"}


def _load_risk_override():
    d = _load_json(RISK_OVERRIDE_PATH, {})
    return d if isinstance(d, dict) else {}


def _save_risk_override(d):
    try:
        _save_json(RISK_OVERRIDE_PATH, d if isinstance(d, dict) else {})
    except Exception:              # noqa: BLE001
        pass


def _account_risk_flags(data):
    """v1.6.11：根据事件/账号统计自动标记受限/关注账号。"""
    import re as _re
    from collections import defaultdict as _dd
    accounts = data.get("accounts") or {}
    events = data.get("events") or []
    _rd = _load_json(RISK_EVENTS_PATH, {})
    _rte_all = (_rd.get("events") or []) if isinstance(_rd, dict) else []
    ev = _dd(lambda: {"reject": 0, "45137": 0, "disconnect": 0,
                      "anomaly": 0, "last": "", "peak_reject": 0,
                      "match_reject": 0, "cooldown": 0, "session_closed": 0,
                      "account_switch": 0, "sys_msg": 0})
    for e in events:
        if not isinstance(e, dict):
            continue
        uid = str(e.get("uid") or "").strip()
        line = str(e.get("line") or "")
        if not uid:
            m = _re.search(r"U(\d+)", line)
            uid = m.group(1) if m else ""
        if not uid:
            continue
        typ = str(e.get("type") or "")
        d = ev[uid]
        d["last"] = max(d["last"], str(e.get("ts") or ""))
        if typ == "匹配被拒" or "匹配被拒" in line or "拒绝匹配" in line \
                or "45137 空回执" in line:
            d["reject"] += 1
        if "45137" in line:
            d["45137"] += 1
        if typ == "断线":
            d["disconnect"] += 1
        if typ == "异常结束":
            d["anomaly"] += 1
    for _re in _rte_all:
        if not isinstance(_re, dict):
            continue
        _uid = str(_re.get("uid") or "")
        if not _uid:
            continue
        _kind = str(_re.get("kind") or "")
        d = ev[_uid]
        d["last"] = max(d["last"], str(_re.get("ts") or ""))
        if _kind in ("enter_peak_rejected", "match_rejected_45139",
                     "enter_peak_blocked"):
            d["peak_reject"] += 1
            d["reject"] += 1
        elif _kind == "match_rejected":
            d["match_reject"] += 1
            d["reject"] += 1
        elif _kind == "cooldown_set":
            d["cooldown"] += 1
        elif _kind == "session_closed":
            d["session_closed"] += 1
        elif _kind == "account_switch":
            d["account_switch"] += 1
        elif _kind == "system_message":
            d["sys_msg"] += 1
            d["last"] = max(d["last"], str(_re.get("ts") or ""))

    mids = _dd(list)
    for uid, a in accounts.items():
        mid = str(a.get("mid") or "").strip()
        if mid:
            mids[mid].append(str(uid))
    restricted = set()
    for uid, a in accounts.items():
        uid = str(uid)
        e = ev.get(uid) or {}
        if (int(a.get("match_reject") or 0) > 0
                or int(e.get("reject") or 0) > 0
                or int(e.get("45137") or 0) > 0
                or int(e.get("peak_reject") or 0) > 0
                or int(e.get("match_reject") or 0) > 0
                or int(e.get("sys_msg") or 0) > 0):
            restricted.add(uid)

    out = {}
    for uid, a in accounts.items():
        uid = str(uid)
        e = ev.get(uid) or {}
        reject = max(int(a.get("match_reject") or 0),
                     int(e.get("reject") or 0), int(e.get("45137") or 0),
                     int(e.get("peak_reject") or 0),
                     int(e.get("match_reject") or 0))
        games = int(a.get("games") or 0)
        abn = int(a.get("abnormal") or 0)
        disc = max(int(a.get("disconnect") or 0), int(e.get("disconnect") or 0))
        reasons = []
        level = "normal"
        _sys = int(e.get("sys_msg") or 0)
        if reject > 0 or _sys > 0:
            level = "restricted"
            if reject > 0:
                reasons.append("匹配被拒/45137 共 %d 次" % reject)
            if _sys > 0:
                reasons.append("系统消息命中限制/禁赛 %d 次" % _sys)
        elif str(uid) not in restricted:
            mid = str(a.get("mid") or "").strip()
            same_bad = [u for u in (mids.get(mid) or [])
                        if u != uid and u in restricted]
            if same_bad:
                level = "watch"
                reasons.append("同机存在受限账号 %s" % ",".join(same_bad[:3]))
        if level == "normal" and (abn >= 3 or (games and abn / games >= 0.3)
                                  or disc >= 5 or int(e.get("anomaly") or 0) >= 3):
            level = "watch"
            reasons.append("异常 %d / 断线 %d" % (abn, disc))
        _old_versions = (
            "1.0.93", "1.0.94", "1.1.1", "1.2.1", "1.2.3", "1.2.8",
            "1.2.9", "1.3.3", "1.3.4", "1.3.6", "1.3.10", "1.4.3",
            "1.4.7")
        if str(a.get("version") or "") in _old_versions:
            if level == "normal":
                level = "watch"
            reasons.append("旧版本 v%s" % a.get("version"))
        out[uid] = {
            "level": level,
            "label": {"restricted": "受限", "watch": "关注"}.get(level, "正常"),
            "reasons": reasons,
            "reject": reject, "abnormal": abn,
            "disconnect": disc,
            "last": str(a.get("last") or ""),
        }
    # v1.7.2：人工“允许测试”覆盖（只改展示/筛选，不解除服务器限制）
    _ov = _load_risk_override()
    for uid, info in out.items():
        _o = _ov.get(str(uid))
        if not isinstance(_o, dict) or not _o.get("allow_test"):
            continue
        info["original_level"] = info.get("level")
        info["override"] = True
        info["level"] = "allow"
        info["label"] = "测试中"
        _r = list(info.get("reasons") or [])
        _r.insert(0, "人工允许测试（%s）"
                  % str(_o.get("note") or "不解除服务器限制"))
        info["reasons"] = _r
    return out


def _load_env_override():
    d = _load_json(ENV_OVERRIDE_PATH, {})
    return d if isinstance(d, dict) else {}


def _save_env_override(d):
    try:
        _save_json(ENV_OVERRIDE_PATH, d if isinstance(d, dict) else {})
    except Exception:              # noqa: BLE001
        pass


def _load_cooldown_clear():
    d = _load_json(COOLDOWN_CLEAR_PATH, {})
    return d if isinstance(d, dict) else {}


def _save_cooldown_clear(d):
    try:
        _save_json(COOLDOWN_CLEAR_PATH, d if isinstance(d, dict) else {})
    except Exception:              # noqa: BLE001
        pass


def _cooldown_rows(data):
    """最近冷却事件 + 后台解除记录（后台展示/操作）。"""
    rd = _load_json(RISK_EVENTS_PATH, {})
    evs = (rd.get("events") or []) if isinstance(rd, dict) else []
    accounts = data.get("accounts") or {}
    try:
        flags = _account_risk_flags(data)
    except Exception:              # noqa: BLE001
        flags = {}
    per = {}
    for e in evs:
        if not isinstance(e, dict):
            continue
        uid = str(e.get("uid") or "")
        kind = str(e.get("kind") or "")
        if not uid or kind not in ("cooldown_set", "account_switch",
                                   "match_rejected_45139", "match_rejected",
                                   "enter_peak_rejected", "enter_peak_blocked"):
            continue
        ts = str(e.get("ts") or "")
        try:
            t = time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))
        except Exception:          # noqa: BLE001
            t = 0
        d = per.setdefault(uid, {"ts": "", "epoch": 0, "kind": "",
                                 "reason": "", "minutes": 0,
                                 "until_epoch": 0})
        if t >= d["epoch"]:
            d.update({"ts": ts, "epoch": t, "kind": kind})
            if kind == "cooldown_set":
                try:
                    m = int(e.get("minutes") or 0)
                except (TypeError, ValueError):
                    m = 0
                d["reason"] = str(e.get("reason") or "")
                d["minutes"] = m
                d["until_epoch"] = t + m * 60
            elif kind == "account_switch":
                d["reason"] = "同机切换账号"
                d["minutes"] = 10
                d["until_epoch"] = t + 600
            elif kind in ("match_rejected_45139", "match_rejected"):
                d["reason"] = "匹配被拒（45139）"
                d["minutes"] = 30
                d["until_epoch"] = t + 1800
            elif kind in ("enter_peak_rejected", "enter_peak_blocked"):
                d["reason"] = "进巅峰被拒（45137）"
                d["minutes"] = 30
                d["until_epoch"] = t + 1800
    clears = _load_cooldown_clear()
    now = time.time()
    rows = []
    for uid, acc in accounts.items():
        uid = str(uid)
        d = per.get(uid) or {}
        cl = clears.get(uid) if isinstance(clears.get(uid), dict) else {}
        cl_ts = float(cl.get("ts") or 0)
        cleared = bool(cl_ts and cl_ts >= float(d.get("epoch") or 0))
        until = float(d.get("until_epoch") or 0)
        remain = max(0, int(until - now + 0.999)) if until > now else 0
        rows.append({
            "uid": uid,
            "version": str(acc.get("version") or "-"),
            "risk_level": (flags.get(uid) or {}).get("level") or "normal",
            "last_kind": str(d.get("kind") or ""),
            "last_ts": str(d.get("ts") or ""),
            "reason": str(d.get("reason") or ""),
            "minutes": int(d.get("minutes") or 0),
            "until": (time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.localtime(until)) if until else ""),
            "remaining_s": remain,
            "cleared": cleared,
            "cleared_ts": (time.strftime("%Y-%m-%d %H:%M:%S",
                                         time.localtime(cl_ts)) if cl_ts else ""),
            "clear_note": str(cl.get("note") or ""),
            "clear_epoch": cl_ts,
            "last_epoch": float(d.get("epoch") or 0),
            "last": str(acc.get("last") or ""),
            "games": int(acc.get("games") or 0),
        })
    rows.sort(key=lambda x: (x["last_epoch"], x["last"]), reverse=True)
    return {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "rows": rows,
            "clears": clears}


def _publish_cooldown_clear(cfg, d, data=None):
    """发布 seer/cooldown_clear.json：客户端读取后按 ts 清除本地冷却。"""
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    clears = _load_cooldown_clear()
    now = time.time()
    out = {}
    for uid, c in clears.items():
        if not isinstance(c, dict):
            continue
        try:
            ts = float(c.get("ts") or 0)
        except (TypeError, ValueError):
            ts = 0
        if ts and now - ts <= 7 * 86400:
            out[str(uid)] = {"ts": ts, "note": str(c.get("note") or "")[:100]}
    payload = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
               "clears": out}
    cfg_d = d.setdefault("cfg", {})
    try:
        _oss_put(cfg, bucket, endpoint, prefix + "cooldown_clear.json",
                 json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        cfg_d["cooldown_publish_msg"] = "发布失败：%s" % (str(e)[:160],)
        return False
    cfg_d["cooldown_published"] = payload["updated"]
    cfg_d["cooldown_publish_msg"] = "已发布 %d 个解除冷却记录" % len(out)
    return True


def _build_environments(data):
    """环境登记：一个 mid 视为一个设备环境，聚合账号/网络/被拒/异常。"""
    import hashlib as _hl
    from collections import Counter as _C
    accounts = data.get("accounts") or {}
    try:
        rflags = _account_risk_flags(data)
    except Exception:              # noqa: BLE001
        rflags = {}
    rd = _load_json(RISK_EVENTS_PATH, {})
    rte = (rd.get("events") or []) if isinstance(rd, dict) else []
    ev_by_uid = {}
    for e in rte:
        if isinstance(e, dict):
            ev_by_uid.setdefault(str(e.get("uid") or ""), []).append(e)

    def _eid(mid):
        return "ENV-" + _hl.sha1(str(mid).encode("utf-8")).hexdigest()[:10].upper()

    envs = {}

    def _get(mid, uid):
        key = _eid(mid) if mid else "ENV-UNKNOWN-%s" % uid
        e = envs.get(key)
        if e is None:
            e = envs[key] = {
                "env_id": key, "mid": mid, "accounts": [],
                "install_ids": [], "pub_ips": [], "local_ips": [],
                "servers": [], "versions": [], "games": 0, "wins": 0,
                "losses": 0, "abnormal": 0, "account_reject": 0,
                "rejects": 0, "enter_rejects": 0, "match_rejects": 0,
                "anomalies": 0, "bp_fallback": 0, "hp_unknown": 0,
                "settle_miss": 0, "system_msg": 0, "switches": 0,
                "first": "", "last": "", "_restricted": 0, "_watch": 0,
                "_games_flagged": 0,
            }
        return e

    for uid, acc in accounts.items():
        uid = str(uid)
        mids = [str(x) for x in (acc.get("mids") or []) if x]
        if acc.get("mid") and str(acc["mid"]) not in mids:
            mids.insert(0, str(acc["mid"]))
        if not mids:
            mids = [""]
        rk = rflags.get(uid) or {}
        evs = ev_by_uid.get(uid, [])
        pub = []
        local = []
        servers = []
        c = _C()
        for ev in evs:
            k = str(ev.get("kind") or "")
            c[k] += 1
            if ev.get("pub_ip_hash"):
                pub.append(str(ev["pub_ip_hash"]))
            if ev.get("local_ip_hash"):
                local.append(str(ev["local_ip_hash"]))
            if ev.get("server_ip_hash"):
                servers.append("%s:%s" % (ev.get("server_ip_hash"),
                                          ev.get("server_port") or ""))
        for mid in mids:
            e = _get(mid, uid)
            if uid not in e["accounts"]:
                e["accounts"].append(uid)
            if acc.get("install_id") and acc["install_id"] not in e["install_ids"]:
                e["install_ids"].append(str(acc["install_id"]))
            for x in pub:
                if x not in e["pub_ips"]:
                    e["pub_ips"].append(x)
            for x in local:
                if x not in e["local_ips"]:
                    e["local_ips"].append(x)
            for x in servers:
                if x not in e["servers"]:
                    e["servers"].append(x)
            if acc.get("version") and str(acc["version"]) not in e["versions"]:
                e["versions"].append(str(acc["version"]))
            if rk.get("level") == "restricted":
                e["_restricted"] += 1
            elif rk.get("level") == "watch":
                e["_watch"] += 1
            # 统计只记到主设备，避免多 mid 重复
            if mid == mids[0]:
                e["games"] += int(acc.get("games") or 0)
                e["wins"] += int(acc.get("wins") or 0)
                e["losses"] += int(acc.get("losses") or 0)
                e["abnormal"] += int(acc.get("abnormal") or 0)
                e["account_reject"] += int(acc.get("match_reject") or 0)
                e["rejects"] += c.get("enter_peak_rejected", 0) + \
                    c.get("enter_peak_blocked", 0) + \
                    c.get("match_rejected_45139", 0) + \
                    c.get("match_rejected", 0)
                e["enter_rejects"] += c.get("enter_peak_rejected", 0) + \
                    c.get("enter_peak_blocked", 0)
                e["match_rejects"] += c.get("match_rejected_45139", 0) + \
                    c.get("match_rejected", 0)
                e["anomalies"] += c.get("anomaly_abort", 0) + \
                    c.get("risk_abort", 0) + c.get("settle_abort", 0)
                e["bp_fallback"] += c.get("bp_fallback", 0)
                e["hp_unknown"] += c.get("hp_unknown", 0)
                e["settle_miss"] += c.get("settle_miss", 0)
                e["system_msg"] += c.get("system_message", 0)
                e["switches"] += c.get("account_switch", 0)
                f = str(acc.get("first") or "")
                l = str(acc.get("last") or "")
                if f and (not e["first"] or f < e["first"]):
                    e["first"] = f
                if l > e["last"]:
                    e["last"] = l

    # 同网络归因
    pub_to_envs = {}
    for e in envs.values():
        for ip in e["pub_ips"]:
            pub_to_envs.setdefault(ip, set()).add(e["env_id"])
    for e in envs.values():
        reasons = []
        level = "unknown"
        restricted_n = e["_restricted"]
        rejects = max(e["rejects"], e["account_reject"])
        if restricted_n > 0 or e["enter_rejects"] > 0 or e["match_rejects"] > 0:
            level = "contaminated"
        elif e["_watch"] > 0 or len(e["accounts"]) >= 2 or e["abnormal"] > 0:
            level = "watch"
        elif e["games"] > 0:
            level = "clean"
        if level == "contaminated":
            reasons.append("含受限账号 %d 个" % restricted_n if restricted_n
                           else "存在 45137/45139 拒绝")
        if level == "watch" and e["_watch"] > 0:
            reasons.append("含关注账号 %d 个" % e["_watch"])
        if rejects:
            reasons.append("被拒 %d 次（进巅峰 %d / 匹配 %d）" % (
                rejects, e["enter_rejects"], e["match_rejects"]))
        if len(e["accounts"]) >= 2:
            reasons.append("同环境 %d 个账号" % len(e["accounts"]))
        if e["abnormal"] > 0 or e["anomalies"] > 0:
            reasons.append("异常 %d 局" % max(e["abnormal"], e["anomalies"]))
        if e["system_msg"] > 0:
            reasons.append("系统消息命中 %d 次" % e["system_msg"])
        # 同 IP 的其它环境被污染 → 至少关注
        shared_bad = []
        for ip in e["pub_ips"]:
            for oid in pub_to_envs.get(ip, ()):
                if oid != e["env_id"]:
                    o = envs.get(oid) or {}
                    if (o.get("_restricted") or o.get("enter_rejects")
                            or o.get("match_rejects")):
                        shared_bad.append(oid)
        if shared_bad:
            reasons.append("同 IP 存在污染环境 %s" % ",".join(shared_bad[:3]))
            if level == "clean":
                level = "watch"
        if e["switches"] > 0:
            reasons.append("同机切号 %d 次" % e["switches"])
        if not e["pub_ips"]:
            reasons.append("无公网IP数据（旧版/未上报）")
        e["level"] = level
        e["label"] = {"contaminated": "污染", "watch": "关注",
                      "clean": "干净", "unknown": "未知"}.get(level, "未知")
        e["reasons"] = reasons
        for k in ("_restricted", "_watch", "_games_flagged"):
            e.pop(k, None)
        e["rejects_total"] = rejects
        e["has_pub_ip"] = bool(e["pub_ips"])
        e["pub_ip_hash"] = e["pub_ips"][0] if e["pub_ips"] else ""
        e["last_pub_ip_hash"] = e["pub_ips"][-1] if e["pub_ips"] else ""
    # 人工覆盖：允许测试 / 标记干净（不改变真实统计，只改展示与客户端预检）
    _ov = _load_env_override()
    for e in envs.values():
        o = _ov.get(str(e.get("env_id") or ""))
        if not isinstance(o, dict):
            continue
        if not (o.get("allow_test") or o.get("mark_clean")):
            continue
        e["original_level"] = e.get("level")
        e["original_label"] = e.get("label")
        e["override"] = True
        e["override_note"] = str(o.get("note") or "")
        _r = list(e.get("reasons") or [])
        if o.get("mark_clean"):
            e["level"] = "clean"
            e["label"] = "干净"
            _r.insert(0, "人工标记干净（%s）"
                      % (e["override_note"] or "仅后台标记"))
        else:
            e["level"] = "allow"
            e["label"] = "测试中"
            _r.insert(0, "人工允许测试（%s）"
                      % (e["override_note"] or "不改变服务器限制"))
        e["reasons"] = _r
    rows = list(envs.values())
    rows.sort(key=lambda x: x["last"], reverse=True)
    rows.sort(key=lambda x: (
        0 if x["level"] == "contaminated" else
        1 if x["level"] == "watch" else
        2 if x["level"] == "allow" else
        3 if x["level"] == "unknown" else 4))
    counts = {"total": len(rows),
              "contaminated": sum(1 for x in rows if x["level"] == "contaminated"),
              "watch": sum(1 for x in rows if x["level"] == "watch"),
              "clean": sum(1 for x in rows if x["level"] == "clean"),
              "allow": sum(1 for x in rows if x["level"] == "allow"),
              "unknown": sum(1 for x in rows if x["level"] == "unknown")}
    payload = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
               "counts": counts, "rows": rows,
               "shared_ips": {ip: sorted(v) for ip, v in pub_to_envs.items()
                              if len(v) > 1}}
    try:
        _save_json(os.path.join(WORK, "admin_environments.json"), payload)
    except Exception:              # noqa: BLE001
        pass
    return payload


def _api_admin(data, path, q):
    """只读 JSON API（供新版 Square UI 前端使用）。"""
    accounts = data.get("accounts") or {}
    battles = data.get("battles") or []
    files = data.get("files") or {}

    def _qv(name, default=""):
        try:
            return str((q.get(name) or [default])[0]).strip()
        except Exception:              # noqa: BLE001
            return default

    if path == "/api/admin/overview":
        wins = sum(1 for b in battles if b.get("won"))
        abn = sum(1 for b in battles
                  if b.get("reason") not in (0, 8, None))
        reject = sum(int(a.get("match_reject") or 0)
                     for a in accounts.values())
        # 每日趋势（最近 14 天）
        days = {}
        for b in battles:
            d = str(b.get("ts") or "")[:10]
            if not d:
                continue
            it = days.setdefault(d, {"date": d, "games": 0, "wins": 0,
                                     "abnormal": 0})
            it["games"] += 1
            if b.get("won"):
                it["wins"] += 1
            if b.get("reason") not in (0, 8, None):
                it["abnormal"] += 1
        daily = [days[k] for k in sorted(days)][-14:]
        for it in daily:
            it["winrate"] = round(100.0 * it["wins"] / it["games"], 1) \
                if it["games"] else 0
        # 版本分布
        vmap = {}
        for uid, a in accounts.items():
            v = str(a.get("version") or "未知")
            it = vmap.setdefault(v, {"version": v, "accounts": 0,
                                     "games": 0, "wins": 0})
            it["accounts"] += 1
            it["games"] += int(a.get("games") or 0)
            it["wins"] += int(a.get("wins") or 0)
        versions = sorted(vmap.values(), key=lambda x: -x["accounts"])
        for it in versions:
            it["winrate"] = round(100.0 * it["wins"] / it["games"], 1) \
                if it["games"] else 0
        try:
            release = _load_json(RELEASE_PATH, {}) or {}
            latest = str(release.get("version") or "")
        except Exception:              # noqa: BLE001
            latest = ""
        on_latest = sum(1 for a in accounts.values()
                        if latest and str(a.get("version") or "") == latest)
        coverage = round(100.0 * on_latest / len(accounts), 1) if accounts else 0
        today = time.strftime("%Y-%m-%d")
        today_games = sum(1 for b in battles
                          if str(b.get("ts") or "")[:10] == today)
        recent = sorted(battles, key=lambda x: str(x.get("ts") or ""),
                        reverse=True)[:15]
        recent = [{
            "ts": b.get("ts"), "uid": b.get("uid"),
            "mode": b.get("mode"), "rounds": b.get("rounds"),
            "dur": b.get("dur"), "result": b.get("result"),
            "reason": b.get("reason"), "version": b.get("version"),
            "won": bool(b.get("won")),
        } for b in recent]
        alerts = []
        if reject >= 20:
            alerts.append({"level": "warn",
                           "text": "匹配被拒累计 %d 次：注意账号临时限制或非开放时段。"
                                   % reject})
        if latest and coverage < 80:
            alerts.append({"level": "warn",
                           "text": "最新版本 %s 覆盖率仅 %.0f%%，建议提醒群友升级。"
                                   % (latest, coverage)})
        return {
            "last_sync": data.get("last_sync") or "",
            "stats": {
                "files": len(files), "accounts": len(accounts),
                "battles": len(battles), "wins": wins,
                "winrate": round(100.0 * wins / len(battles), 1)
                           if battles else 0,
                "abnormal": abn, "match_reject": reject,
                "today_games": today_games,
            },
            "latest_version": latest, "latest_coverage": coverage,
            "daily": daily, "versions": versions,
            "recent": recent, "alerts": alerts,
        }

    if path == "/api/admin/accounts":
        uid_f = _qv("uid")
        ver_f = _qv("ver")
        tag_f = _qv("tag")
        status_f = _qv("status", "all") or "all"
        sort_key = _qv("sort", "games") or "games"
        order = (_qv("order", "desc") or "desc").lower()
        try:
            per_page = int(_qv("per_page", "20") or 20)
        except ValueError:
            per_page = 20
        per_page = max(10, min(200, per_page))
        try:
            page = max(1, int(_qv("page", "1") or 1))
        except ValueError:
            page = 1
        notes = _load_notes()
        rflags = _account_risk_flags(data)
        today = time.strftime("%Y-%m-%d")

        def _tag(a):
            return (notes.get(str(a.get("uid") or "")) or {}).get("tag") or ""

        def _issue(a):
            return (int(a.get("match_reject") or 0) >= 5
                    or int(a.get("abnormal") or 0) >= 3
                    or int(a.get("disconnect") or 0) >= 5)

        def _wr(a):
            g = int(a.get("games") or 0)
            return (100.0 * int(a.get("wins") or 0) / g) if g else 0.0

        def _avg(a, key):
            try:
                return (a.get(key + "_sum", 0) / a[key]) if a.get(key) else 0
            except Exception:          # noqa: BLE001
                return 0

        def _sort_val(a):
            if sort_key == "uid":
                s = str(a.get("uid") or "")
                return int(s) if s.isdigit() else 0
            if sort_key == "version":
                return str(a.get("version") or "")
            if sort_key == "last":
                return str(a.get("last") or "")
            if sort_key == "wins":
                return int(a.get("wins") or 0)
            if sort_key == "winrate":
                return _wr(a)
            if sort_key == "abnormal":
                return int(a.get("abnormal") or 0)
            if sort_key == "reject":
                return int(a.get("match_reject") or 0)
            if sort_key == "disconnect":
                return int(a.get("disconnect") or 0)
            if sort_key == "rounds":
                return _avg(a, "rounds")
            if sort_key == "dur":
                return _avg(a, "dur")
            return int(a.get("games") or 0)

        rows = []
        for a in accounts.values():
            uid = str(a.get("uid") or "")
            if uid_f and uid_f not in uid:
                continue
            if ver_f and str(a.get("version") or "") != ver_f:
                continue
            if tag_f and _tag(a) != tag_f:
                continue
            if status_f == "issue" and not _issue(a):
                continue
            if status_f == "restrict" and int(a.get("match_reject") or 0) < 5:
                continue
            if status_f == "games" and not int(a.get("games") or 0):
                continue
            if status_f == "nogames" and int(a.get("games") or 0):
                continue
            if status_f == "today" and str(a.get("last") or "")[:10] != today:
                continue
            _rf = (rflags.get(str(a.get("uid") or "")) or {})
            if status_f == "risk" and _rf.get("level") == "normal":
                continue
            if status_f == "restricted" and _rf.get("level") != "restricted":
                continue
            if status_f == "allow" and _rf.get("level") != "allow":
                continue
            rows.append(a)
        rows.sort(key=_sort_val, reverse=(order == "desc"))
        total = len(rows)
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, pages)
        page_rows = rows[(page - 1) * per_page:page * per_page]
        out_rows = []
        for a in page_rows:
            uid = str(a.get("uid") or "")
            nt = notes.get(uid) or {}
            fill = str(a.get("invite") or "").strip().upper()
            owner = _decode_invite(fill) if fill else None
            if fill and not owner:
                try:
                    for it in (_load_dist().get("items") or []):
                        if str(it.get("code") or "").upper() == fill:
                            owner = it.get("owner_uid") or None
                            break
                except Exception:      # noqa: BLE001
                    pass
            _rf2 = (rflags.get(uid) or {})
            out_rows.append({
                "uid": uid, "version": a.get("version") or "-",
                "risk_level": _rf2.get("level") or "normal",
                "risk_label": _rf2.get("label") or "正常",
                "risk_reasons": _rf2.get("reasons") or [],
                "games": int(a.get("games") or 0),
                "wins": int(a.get("wins") or 0),
                "losses": int(a.get("losses") or 0),
                "winrate": round(_wr(a), 1),
                "abnormal": int(a.get("abnormal") or 0),
                "not_started": int(a.get("not_started") or 0),
                "match_reject": int(a.get("match_reject") or 0),
                "disconnect": int(a.get("disconnect") or 0),
                "avg_round": round(_avg(a, "rounds"), 1),
                "avg_dur": round(_avg(a, "dur"), 0),
                "modes": a.get("modes") or {},
                "last": a.get("last") or "-",
                "tag": nt.get("tag") or "",
                "note": nt.get("note") or "",
                "issue": _issue(a),
                "my_code": _make_invite(uid),
                "invite": fill, "inviter_uid": owner,
            })
        versions = sorted({str(a.get("version") or "") for a in
                           accounts.values() if a.get("version")})
        return {
            "total_accounts": len(accounts), "filtered": total,
            "page": page, "pages": pages, "per_page": per_page,
            "sort": sort_key, "order": order, "versions": versions,
            "rows": out_rows,
        }

    if path == "/api/admin/ai":
        from collections import Counter, defaultdict
        cur = _load_json_raw(AI_PATH, {})
        if not isinstance(cur, dict):
            cur = {}
        events = [e for e in (cur.get("events") or []) if isinstance(e, dict)]
        total = len(events)
        speed = Counter()
        sw_eval = sw_signal = sw_applied = 0
        skill_rounds = 0
        anomaly, risk, ver, modes = Counter(), Counter(), Counter(), Counter()
        wins = sum(1 for e in events if e.get("won"))
        rounds_sum = sum(int(e.get("rounds") or 0) for e in events)
        dur_sum = sum(float(e.get("dur") or 0) for e in events)
        sig_win = sig_n = nosig_win = nosig_n = 0
        anom_win = anom_n = noanom_win = noanom_n = 0
        by_uid = defaultdict(lambda: {
            "battles": 0, "wins": 0, "speed": Counter(), "sig": 0,
            "applied": 0, "anom": 0, "vers": set(), "last": ""})
        for e in events:
            uid = str(e.get("uid") or "-")
            u = by_uid[uid]
            u["battles"] += 1
            u["wins"] += 1 if e.get("won") else 0
            u["vers"].add(str(e.get("version") or "-"))
            u["last"] = max(u["last"], str(e.get("ts") or ""))
            spd = e.get("speed") or {}
            for k in ("faster", "slower", "unknown"):
                try:
                    v = int(spd.get(k) or 0)
                except (TypeError, ValueError):
                    v = 0
                speed[k] += v
                u["speed"][k] += v
            try:
                sw_eval += int(e.get("switch_eval") or 0)
                _sig = int(e.get("switch_signal") or 0)
                sw_signal += _sig
                u["sig"] += _sig
                _app = int(e.get("switch_applied") or 0)
                sw_applied += _app
                u["applied"] += _app
                skill_rounds += int(e.get("skill_rounds") or 0)
            except (TypeError, ValueError):
                _sig = 0
            an = e.get("anomaly") or []
            if an:
                u["anom"] += len(an)
                for a in an:
                    anomaly[str(a)] += 1
                anom_n += 1
                anom_win += 1 if e.get("won") else 0
            else:
                noanom_n += 1
                noanom_win += 1 if e.get("won") else 0
            if _sig > 0:
                sig_n += 1
                sig_win += 1 if e.get("won") else 0
            else:
                nosig_n += 1
                nosig_win += 1 if e.get("won") else 0
            for r in (e.get("risk") or []):
                risk[str(r)] += 1
            ver[str(e.get("version") or "-")] += 1
            modes[str(e.get("mode") or "-")] += 1

        def _p2(a, b):
            return round(100.0 * a / b, 1) if b else 0

        urows = []
        for uid, u in sorted(by_uid.items(), key=lambda kv: -kv[1]["battles"]):
            sp_total = sum(u["speed"].values()) or 1
            urows.append({
                "uid": uid, "versions": sorted(u["vers"]),
                "battles": u["battles"],
                "winrate": _p2(u["wins"], u["battles"]),
                "faster_pct": round(100 * u["speed"]["faster"] / sp_total, 1),
                "slower_pct": round(100 * u["speed"]["slower"] / sp_total, 1),
                "signals": u["sig"], "applied": u["applied"],
                "last": u["last"],
            })
        latest = [{
            "ts": e.get("ts"), "uid": e.get("uid"),
            "version": e.get("version"),
            "mode": "6v6" if int(e.get("mode") or 1) == 2 else "3v3",
            "won": bool(e.get("won")), "rounds": int(e.get("rounds") or 0),
            "faster": int((e.get("speed") or {}).get("faster") or 0),
            "slower": int((e.get("speed") or {}).get("slower") or 0),
            "signals": int(e.get("switch_signal") or 0),
        } for e in reversed(events[-20:])]
        return {
            "updated": cur.get("updated") or "", "total": total,
            "accounts": len(by_uid),
            "winrate": _p2(wins, total),
            "avg_rounds": round(rounds_sum / total, 1) if total else 0,
            "avg_dur": round(dur_sum / total, 1) if total else 0,
            "switch_signal": sw_signal,
            "anomaly_total": sum(anomaly.values()),
            "speed": dict(speed), "switch": {
                "eval": sw_eval, "signal": sw_signal, "applied": sw_applied,
                "signal_rate": _p2(sw_signal, sw_eval),
                "apply_rate": _p2(sw_applied, sw_signal),
                "sig_winrate": _p2(sig_win, sig_n), "sig_n": sig_n,
                "nosig_winrate": _p2(nosig_win, nosig_n), "nosig_n": nosig_n,
                "skill_rounds": skill_rounds,
            },
            "anomaly": dict(anomaly), "risk": dict(risk),
            "anomaly_winrate": _p2(anom_win, anom_n), "anomaly_n": anom_n,
            "noanomaly_winrate": _p2(noanom_win, noanom_n),
            "noanomaly_n": noanom_n,
            "versions": dict(ver), "modes": dict(modes),
            "by_uid": urows, "latest": latest,
        }

    if path == "/api/admin/knowledge":
        import sys as _sys
        if WORK not in _sys.path:
            _sys.path.insert(0, WORK)
        out = {"skills": {}, "speed": {"total": 0, "rows": []},
               "risk": {"updated": "", "entries": []}, "search": []}
        qtext = _qv("q")
        try:
            import skill_effects as SK
            SK._ensure()
            mv = SK._COMPILED or {}
            ef = SK.load_effects() if hasattr(SK, "load_effects") else {}
            tagged = sum(1 for r in mv.values() if r.get("tags"))
            out["skills"] = {"moves": len(mv), "effects": len(ef or {}),
                             "tagged": tagged}
            if qtext:
                out["search"] = [{
                    "id": r.get("id"), "name": r.get("name") or "-",
                    "power": int(r.get("power") or 0),
                    "type_name": r.get("type_name") or "-",
                    "category_name": r.get("category_name") or "-",
                    "priority": int(r.get("priority") or 0),
                    "tags": r.get("tags") or [],
                    "effects": "；".join((e.get("info") or "")[:40]
                                         for e in (r.get("effects") or [])[:2]),
                } for r in SK.search(qtext, limit=100)]
        except Exception as e:         # noqa: BLE001
            out["skills"] = {"error": str(e)[:200]}
        try:
            import speed_data as SD
            spd = _load_json_raw(SPEED_PATH, {})
            items = []
            for sid, rec in (spd or {}).items():
                try:
                    items.append((int(sid), rec))
                except (TypeError, ValueError):
                    continue
            items.sort(key=lambda x: -int((x[1] or {}).get("n") or 0))
            out["speed"]["total"] = sum(int((r or {}).get("n") or 0)
                                        for _, r in items)
            for sid, rec in items[:200]:
                out["speed"]["rows"].append({
                    "id": sid, "name": SD.species_name(sid) or "-",
                    "base": SD.base_speed(sid),
                    "lo": rec.get("lo"), "hi": rec.get("hi"),
                    "n": int(rec.get("n") or 0),
                })
        except Exception as e:         # noqa: BLE001
            out["speed"]["error"] = str(e)[:200]
        try:
            rk = _load_json_raw(RISK_KB_PATH, {})
            if not isinstance(rk, dict):
                rk = {}
            out["risk"] = {
                "updated": rk.get("updated") or "",
                "entries": [e for e in (rk.get("entries") or [])
                            if isinstance(e, dict)],
            }
        except Exception as e:         # noqa: BLE001
            out["risk"]["error"] = str(e)[:200]
        return out

    if path == "/api/admin/release":
        rel = _load_json(RELEASE_PATH, DEFAULT_RELEASE)
        try:
            ver = str(rel.get("version") or "").lstrip("v")
        except Exception:              # noqa: BLE001
            ver = ""
        files = []
        dist_dir = os.path.join(WORK, "dist")
        try:
            for fn in sorted(os.listdir(dist_dir), reverse=True):
                if not fn.lower().endswith(".zip"):
                    continue
                fp = os.path.join(dist_dir, fn)
                try:
                    size = os.path.getsize(fp)
                except OSError:
                    size = 0
                files.append({"name": fn, "size": size,
                              "mtime": time.strftime(
                                  "%Y-%m-%d %H:%M",
                                  time.localtime(os.path.getmtime(fp)))})
        except OSError:
            pass
        latest = str(rel.get("version") or "")
        accounts = data.get("accounts") or {}
        on_latest = sum(1 for a in accounts.values()
                        if latest and str(a.get("version") or "") == latest)
        return {
            "release": rel, "version": ver,
            "last_publish": LAST_PUBLISH,
            "dist_files": files[:30],
            "coverage": {
                "latest": latest,
                "accounts": len(accounts),
                "on_latest": on_latest,
                "pct": round(100.0 * on_latest / len(accounts), 1)
                if accounts else 0,
            },
        }

    if path == "/api/admin/cooldowns":
        return _cooldown_rows(data)

    if path == "/api/admin/environments":
        env = _build_environments(data)
        return env

    if path == "/api/admin/risk_timeline":
        _uid = _qv("uid")
        _kind = _qv("kind")
        try:
            _lim = max(1, min(500, int(_qv("limit", "200") or 200)))
        except ValueError:
            _lim = 200
        rd = _load_json(RISK_EVENTS_PATH, {})
        arr = (rd.get("events") or []) if isinstance(rd, dict) else []
        rows = []
        for e in reversed(arr):
            if not isinstance(e, dict):
                continue
            if _uid and str(e.get("uid") or "") != _uid:
                continue
            if _kind and str(e.get("kind") or "") != _kind:
                continue
            rows.append(e)
            if len(rows) >= _lim:
                break
        kinds = {}
        for e in arr:
            if isinstance(e, dict):
                k = str(e.get("kind") or "")
                kinds[k] = kinds.get(k, 0) + 1
        return {"updated": (rd or {}).get("updated") or "",
                "total": len(arr), "rows": rows, "kinds": kinds}

    if path == "/api/admin/risk":
        d = _load_dist()
        risk = _load_risk()
        try:
            el = _dist_eligibility(data)
        except Exception:              # noqa: BLE001
            el = {}
        def _conv(v):
            if isinstance(v, dict):
                return {str(k): _conv(x) for k, x in v.items()}
            if isinstance(v, (set, tuple)):
                return [_conv(x) for x in v]
            if isinstance(v, list):
                return [_conv(x) for x in v]
            try:
                json.dumps(v)
                return v
            except Exception:          # noqa: BLE001
                return str(v)

        _rf = _account_risk_flags(data)
        _auto = [{"uid": uid, **info} for uid, info in _rf.items()
                 if info.get("level") != "normal"]
        _auto.sort(key=lambda x: (x["level"] != "restricted", -x["reject"]))
        return {
            "cfg": _conv(d.get("cfg") or {}),
            "risk": _conv(risk),
            "eligible": _conv({k: v for k, v in el.items()
                                 if k not in ("cfg",)}),
            "auto_flags": _conv(_auto),
        }

    if path == "/api/admin/logs":
        qtext = _qv("q")
        files = data.get("files") or {}
        rows = []
        for name, one in sorted(files.items(),
                                key=lambda x: str(x[1].get("ts") or ""),
                                reverse=True):
            if qtext and (qtext.lower() not in name.lower()
                          and qtext != str(one.get("uid") or "")
                          and qtext.lower() not in
                          str(one.get("version") or "").lower()):
                continue
            rows.append({
                "name": name, "uid": str(one.get("uid") or ""),
                "version": one.get("version") or "-",
                "games": int(one.get("games") or 0),
                "wins": int(one.get("wins") or 0),
                "losses": int(one.get("losses") or 0),
                "abnormal": int(one.get("abnormal") or 0),
                "match_reject": int(one.get("match_reject") or 0),
                "ts": one.get("ts") or "",
            })
        return {"total": len(files), "shown": len(rows),
                "q": qtext, "rows": rows[:500]}

    if path == "/api/admin/feedback":
        items = _load_feedback()
        st = _qv("status")
        rows = []
        for it in reversed(items):
            if st and it.get("status") != st:
                continue
            rows.append({
                "id": int(it.get("id") or 0),
                "ts": it.get("ts") or "",
                "uid": str(it.get("uid") or ""),
                "version": it.get("version") or "-",
                "category": it.get("category") or "-",
                "content": str(it.get("content") or "")[:400],
                "status": it.get("status") or "open",
                "source": it.get("source") or "",
            })
        return {"total": len(items), "items": rows[:300],
                "categories": list(FEEDBACK_CATS)}

    if path == "/api/admin/board":
        accs = list((data.get("accounts") or {}).values())
        files = data.get("files") or {}
        battles = data.get("battles") or []
        now = time.time()

        def _recent(ts, hours=24):
            try:
                return (now - time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M"))
                        <= hours * 3600)
            except Exception:          # noqa: BLE001
                return False

        active = [a for a in accs if _recent(str(a.get("last") or ""))]
        zero = [a for a in accs if not a.get("games")]
        vm = _version_metrics(data)
        vrows = []
        for v in sorted(vm, key=lambda x: -vm[x]["games"]):
            it = vm[v]
            acc_v = [a for a in accs if (a.get("version") or "未知") == v]
            vrows.append({
                "version": v, "accounts": len(acc_v),
                "games": it["games"], "wins": it["wins"],
                "winrate": round(100.0 * it["wins"] / it["games"], 1)
                if it["games"] else 0,
                "abnormal": sum(int(a.get("abnormal") or 0) for a in acc_v),
            })
        arows = [{
            "uid": str(a.get("uid") or ""), "version": a.get("version") or "-",
            "games": int(a.get("games") or 0),
            "wins": int(a.get("wins") or 0),
            "losses": int(a.get("losses") or 0),
            "winrate": round(100.0 * int(a.get("wins") or 0)
                             / int(a.get("games") or 1), 1)
            if a.get("games") else 0,
            "abnormal": int(a.get("abnormal") or 0),
            "match_reject": int(a.get("match_reject") or 0),
            "last": a.get("last") or "-",
        } for a in sorted(accs, key=lambda x: str(x.get("last") or ""),
                          reverse=True)[:30]]
        frows = [{
            "name": name, "uid": str(one.get("uid") or ""),
            "games": int(one.get("games") or 0),
            "version": one.get("version") or "-",
        } for name, one in sorted(files.items(),
                                  key=lambda x: str(x[1].get("sig") or ""),
                                  reverse=True)[:12]]
        brows = [{
            "ts": b.get("ts"), "uid": str(b.get("uid") or ""),
            "mode": b.get("mode") or "-", "rounds": int(b.get("rounds") or 0),
            "dur": b.get("dur") or 0, "result": b.get("result"),
            "won": bool(b.get("won")),
        } for b in battles[:15]]
        latest_upload = ""
        for name in files:
            latest_upload = name
        return {
            "files": len(files), "accounts": len(accs),
            "active24": len(active), "zero_games": len(zero),
            "games": sum(int(a.get("games") or 0) for a in accs),
            "latest_upload": latest_upload,
            "last_sync": data.get("last_sync") or "",
            "versions": vrows, "accounts_rows": arows,
            "files_rows": frows, "recent": brows,
        }

    if path == "/api/admin/batches":
        items = _load_batches()
        return {"items": items}

    if path == "/api/admin/events":
        qtext = _qv("q").lower()
        rows = []
        for e in sorted(data.get("events") or [],
                        key=lambda x: str(x.get("ts") or ""),
                        reverse=True):
            line = str(e.get("line") or "")
            if qtext and qtext not in line.lower():
                continue
            rows.append({"ts": e.get("ts"), "uid": str(e.get("uid") or ""),
                         "type": e.get("type") or "",
                         "line": line[:400]})
            if len(rows) >= 500:
                break
        return {"total": len(data.get("events") or []), "rows": rows}

    if path == "/api/admin/errors":
        _cache = getattr(_api_admin, "_err_cache", None)
        if _cache and time.time() - _cache.get("ts", 0) < 60:
            return _cache["data"]
        rows = []
        seen = set()
        for fp in glob.glob(os.path.join(LOG_DIR, "*.zip")):
            try:
                with zipfile.ZipFile(fp) as zf:
                    for zn in zf.namelist():
                        if not zn.lower().endswith((".log", ".txt")):
                            continue
                        txt = zf.read(zn).decode("utf-8", "replace")
                        for ln in txt.splitlines():
                            if _ERR_RE.search(ln) or "异常" in ln or "失败" in ln:
                                key = ln.strip()[:300]
                                if key in seen:
                                    continue
                                seen.add(key)
                                rows.append({
                                    "file": os.path.basename(fp),
                                    "line": key,
                                })
            except Exception:          # noqa: BLE001
                continue
        _result = {"rows": rows[:300], "total": len(rows)}
        _api_admin._err_cache = {"ts": time.time(), "data": _result}
        return _result

    if path == "/api/admin/versions":
        vm = _version_metrics(data)
        rows = [{
            "version": v,
            "games": vm[v]["games"], "wins": vm[v]["wins"],
            "losses": vm[v]["games"] - vm[v]["wins"],
            "winrate": round(100.0 * vm[v]["wins"] / vm[v]["games"], 1)
            if vm[v]["games"] else 0,
            "avg_rounds": round(vm[v]["rounds"] / vm[v]["games"], 1)
            if vm[v]["games"] else 0,
            "avg_dur": round(vm[v]["dur"] / vm[v]["games"], 1)
            if vm[v]["games"] else 0,
        } for v in sorted(vm, key=lambda x: -vm[x]["games"])]
        return {"rows": rows}

    if path == "/api/admin/config":
        cfg = load_cfg() or {}
        ak = str(cfg.get("ak_id") or "")
        out = {}
        _defaults = {"port": "8765", "auto_sync_min": "1",
                     "alert_sync_min": "30", "alert_reject": "5",
                     "alert_abnormal_pct": "1.0",
                     "alert_reject_pct": "0.2",
                     "log_keep_days": "30", "log_keep_count": "500",
                     "alert_webhook_tpl":
                         '{"msgtype":"text","text":{"content":"{msg}"}}'}
        for k in ("endpoint", "bucket", "port", "auto_sync_min",
                  "alert_sync_min", "alert_reject", "alert_abnormal_pct",
                  "alert_reject_pct", "log_keep_days", "log_keep_count",
                  "alert_webhook", "alert_webhook_tpl"):
            _v = cfg.get(k)
            out[k] = _v if _v not in (None, "") else _defaults.get(k, "")
        out["ak_id"] = (ak[:6] + "***" + ak[-4:]) if len(ak) > 10 else (
            "(未配置)" if not ak else "***")
        out["ak_configured"] = bool(ak)
        out["admin_token_set"] = bool(str(cfg.get("admin_token") or "").strip())
        return {"config": out}

    if path == "/api/admin/users":
        d = _load_users()
        users = []
        for u in (d.get("users") or []):
            if not isinstance(u, dict):
                continue
            users.append({"name": u.get("name") or "",
                          "role": u.get("role") or "viewer"})
        return {"enabled": bool(d.get("enabled")), "users": users}

    if path == "/api/admin/ops":
        lines = []
        try:
            with open(OPS_LOG, encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()[-300:]
        except OSError:
            pass
        return {"total": len(lines), "lines": [x.rstrip() for x in lines]}

    if path == "/api/admin/guide":
        try:
            with open(GUIDE_PATH, encoding="utf-8") as fh:
                txt = fh.read()
        except OSError:
            txt = "指引文件缺失：%s" % GUIDE_PATH
        return {"text": txt}

    if path == "/api/admin/backup":
        try:
            msg = str(load_cfg().get("last_restore_msg") or "")
        except Exception:              # noqa: BLE001
            msg = ""
        return {"last_restore": msg}

    if path == "/api/admin/account":
        uid = _qv("uid")
        acc = accounts.get(uid) or {}
        if not acc:
            return {"error": "not found", "uid": uid}
        notes = _load_notes().get(uid) or {}
        bs = [b for b in battles if str(b.get("uid")) == uid]
        bs = sorted(bs, key=lambda x: str(x.get("ts") or ""),
                    reverse=True)[:60]
        evs = [e for e in (data.get("events") or [])
               if str(e.get("uid")) == uid]
        evs = sorted(evs, key=lambda x: str(x.get("ts") or ""),
                     reverse=True)[:40]
        fill = str(acc.get("invite") or "").strip().upper()
        owner = _decode_invite(fill) if fill else None
        if fill and not owner:
            try:
                for it in (_load_dist().get("items") or []):
                    if str(it.get("code") or "").upper() == fill:
                        owner = it.get("owner_uid") or None
                        break
            except Exception:          # noqa: BLE001
                pass
        since = str(acc.get("invite_since") or "")
        if not since and fill:
            try:
                cand = [str(f.get("ts") or "")
                        for f in (files or {}).values()
                        if str(f.get("uid") or "") == uid
                        and str(f.get("invite") or "").strip().upper() == fill]
                cand = [x for x in cand if x]
                if cand:
                    since = min(cand)
            except Exception:          # noqa: BLE001
                pass
        _rf3 = (_account_risk_flags(data).get(uid) or {})
        _envs = []
        try:
            for _en in (_build_environments(data).get("rows") or []):
                if uid in (_en.get("accounts") or []):
                    _envs.append({"env_id": _en.get("env_id"),
                                  "level": _en.get("level"),
                                  "label": _en.get("label"),
                                  "mid": _en.get("mid"),
                                  "reasons": _en.get("reasons") or []})
        except Exception:              # noqa: BLE001
            pass
        _rd3 = _load_json(RISK_EVENTS_PATH, {})
        _rt3 = [e for e in ((_rd3.get("events") or [])
                            if isinstance(_rd3, dict) else [])
                if isinstance(e, dict) and str(e.get("uid") or "") == uid]
        return {
            "uid": uid,
            "risk": _rf3,
            "environments": _envs,
            "risk_events": _rt3[-50:],
            "account": {
                "version": acc.get("version") or "-",
                "games": int(acc.get("games") or 0),
                "wins": int(acc.get("wins") or 0),
                "losses": int(acc.get("losses") or 0),
                "abnormal": int(acc.get("abnormal") or 0),
                "match_reject": int(acc.get("match_reject") or 0),
                "disconnect": int(acc.get("disconnect") or 0),
                "not_started": int(acc.get("not_started") or 0),
                "last": acc.get("last") or "-",
                "first": acc.get("first") or "-",
                "modes": acc.get("modes") or {},
            },
            "notes": {"tag": notes.get("tag") or "",
                      "note": notes.get("note") or ""},
            "invite": {"my_code": _make_invite(uid), "fill": fill,
                       "inviter_uid": owner, "since": since},
            "battles": [{
                "ts": b.get("ts"), "mode": b.get("mode"),
                "rounds": b.get("rounds") or 0,
                "dur": b.get("dur") or 0,
                "result": b.get("result"),
                "reason": b.get("reason"), "won": bool(b.get("won")),
            } for b in bs],
            "events": [{
                "ts": e.get("ts"), "type": e.get("type"),
                "line": str(e.get("line") or "")[:300],
            } for e in evs],
        }

    if path == "/api/admin/dist":
        d = _load_dist()
        cfg = d.get("cfg") or {}
        items = d.get("items") or []
        item_by_code = {str(x.get("code") or "").upper(): x for x in items}
        accounts = data.get("accounts") or {}
        try:
            per = _dist_account_stats(data)
        except Exception:              # noqa: BLE001
            per = {}
        try:
            multi = _dist_multi_stats(data)
        except Exception:              # noqa: BLE001
            multi = {"per": {}, "cfg": {}}
        pnew = float(cfg.get("price_new") or 0)
        pact = float(cfg.get("price_active") or 0)

        def _rate(v, default):
            try:
                return float(v) if str(v).strip() else default
            except (TypeError, ValueError):
                return default

        promoters = []
        codes = set(per.keys()) | set(item_by_code.keys())
        for code in sorted(codes):
            st = per.get(code) or {"users": 0, "valid_new": 0,
                                   "week_new": 0, "active": 0,
                                   "games": 0, "last": "",
                                   "bound": 0, "qualified": 0, "pending": 0}
            _m = (multi.get("per") or {}).get(code) or {}
            it = item_by_code.get(code) or {}
            owner = it.get("owner_uid") or _decode_invite(code)
            acc = accounts.get(str(owner)) if owner else {}
            _rn = _rate(it.get("rate_new"), pnew)
            _ra = _rate(it.get("rate_active"), pact)
            _mc = multi.get("cfg") or {}
            reward = (_rn * int(_m.get("direct") or st["valid_new"])
                      + _ra * int(_m.get("direct_active") or 0)
                      + _rn * float(_mc.get("l2_new_pct") or 0.3)
                      * int(_m.get("l2") or 0)
                      + _ra * float(_mc.get("l2_active_pct") or 0.2)
                      * int(_m.get("l2_active") or 0)
                      + _rn * float(_mc.get("l3_new_pct") or 0.1)
                      * int(_m.get("l3") or 0)
                      + _ra * float(_mc.get("l3_active_pct") or 0.05)
                      * int(_m.get("l3_active") or 0))
            promoters.append({
                "code": code, "name": it.get("name") or "（客户端自主）",
                "contact": it.get("contact") or "",
                "owner_uid": owner,
                "owner_version": (acc or {}).get("version") or "",
                "owner_games": int((acc or {}).get("games") or 0),
                "owner_last": (acc or {}).get("last") or "",
                "users": st["users"], "valid_new": st["valid_new"],
                "week_new": st["week_new"], "active": st["active"],
                "games": st["games"], "last": st["last"],
                "bound": int(st.get("bound") or 0),
                "qualified": int(_m.get("qualified") or st.get("qualified") or 0),
                "pending": int(st.get("pending") or 0),
                "direct": int(_m.get("direct") or 0),
                "l2": int(_m.get("l2") or 0),
                "l3": int(_m.get("l3") or 0),
                "reward": round(reward, 2),
            })
        promoters.sort(key=lambda x: (-x["valid_new"], -x["users"]))
        return {
            "cfg": dict(cfg, **{
                "max_level": int((multi.get("cfg") or {}).get("max_level") or 3),
                "l2_new_pct": (multi.get("cfg") or {}).get("l2_new_pct", 0.3),
                "l2_active_pct": (multi.get("cfg") or {}).get("l2_active_pct", 0.2),
                "l3_new_pct": (multi.get("cfg") or {}).get("l3_new_pct", 0.1),
                "l3_active_pct": (multi.get("cfg") or {}).get("l3_active_pct", 0.05),
            }),
            "promoters": promoters,
            "paid": d.get("paid") or [],
            "invites": len([a for a in accounts.values()
                            if a.get("invite")]),
        }

    return {"error": "unknown api"}


def _filter_battles(data, q):
    battles = data.get("battles") or []
    uid = (q.get("uid") or [""])[0].strip()
    res = (q.get("result") or [""])[0].strip()
    mode = (q.get("mode") or [""])[0].strip()
    ver = (q.get("ver") or [""])[0].strip()
    datef = (q.get("date") or [""])[0].strip()
    reason = (q.get("reason") or [""])[0].strip()
    quick = (q.get("quick") or [""])[0].strip()
    cutoff = ""
    if datef in ("1", "today"):
        cutoff = time.strftime("%Y-%m-%d")
    elif datef in ("3", "7"):
        cutoff = time.strftime("%Y-%m-%d",
                               time.localtime(time.time() - int(datef) * 86400))
    out = []
    for b in battles:
        if uid and str(b.get("uid")) != uid and uid not in str(b.get("uid")):
            continue
        if res == "win" and not b.get("won"):
            continue
        if res == "lose" and b.get("won"):
            continue
        if mode and mode != (b.get("mode") or ""):
            continue
        if ver and (b.get("version") or "") != ver:
            continue
        if cutoff and str(b.get("ts") or "")[:10] < cutoff:
            continue
        if reason:
            try:
                _rv = int(b.get("reason")) if b.get("reason") is not None else -1
            except (TypeError, ValueError):
                _rv = -1
            try:
                if _rv != int(reason):
                    continue
            except ValueError:
                pass
        if quick == "timeout":
            if int(b.get("reason") or 0) != 2:
                continue
        elif quick == "abnormal":
            if int(b.get("reason") or 0) in (0, 8):
                continue
        elif quick == "fast":
            if int(b.get("rounds") or 0) > 3:
                continue
        out.append(b)
    return out


def _oss_put(cfg, bucket, endpoint, key, data, content_type):
    """用 admin_cfg 里的 AK 上传对象到指定桶（对象级 public-read）。"""
    ak = (cfg.get("ak_id") or "").strip()
    sk = (cfg.get("ak_secret") or "").strip()
    ep = (endpoint or "").strip()
    if ep and not ep.startswith("http"):
        ep = "https://" + ep
    scheme, host = (ep.split("://", 1) if "://" in ep else ("https", ep))
    base = host if host.startswith(bucket + ".") else "%s.%s" % (bucket, host)
    url = "%s://%s/%s" % (scheme, base, key)
    date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    acr = "public-read"
    canon = "x-oss-object-acl:%s\n/%s/%s" % (acr, bucket, key)
    to_sign = "\n".join(["PUT", "", content_type, date, canon])
    sig = base64.b64encode(hmac.new(sk.encode(), to_sign.encode(),
                                    hashlib.sha1).digest()).decode()
    req = urllib.request.Request(url, data=data, method="PUT", headers={
        "Date": date, "Authorization": "OSS %s:%s" % (ak, sig),
        "Content-Type": content_type, "x-oss-object-acl": acr})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.status


_VER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def validate_update_package(version, zip_path=None):
    """发布前校验更新包。返回 (ok, checks)，checks=[(level, name, detail)]。"""
    checks = []

    def add(level, name, detail):
        checks.append((level, name, detail))

    ver = str(version or "").strip().lstrip("vV")
    if not _VER_RE.match(ver):
        add("bad", "版本号格式", "应为 X.Y.Z，实际：%s" % (version or "(空)"))
        return False, checks
    add("ok", "版本号格式", ver)
    dist = os.path.join(WORK, "dist")
    if not zip_path:
        zip_path = os.path.join(dist, "SeerPeakClient-v%s-update.zip" % ver)
    zip_path = os.path.abspath(zip_path)
    if not os.path.isfile(zip_path):
        add("bad", "更新包存在", "找不到：%s" % zip_path)
        return False, checks
    size = os.path.getsize(zip_path)
    add("ok", "更新包存在", "%s（%.1f MB）" % (os.path.basename(zip_path),
                                            size / 1048576.0))
    if not (5 * 1048576 <= size <= 200 * 1048576):
        add("warn", "包大小", "%.1f MB 不在 5~200MB 常见范围" % (size / 1048576.0))
    else:
        add("ok", "包大小", "%.1f MB" % (size / 1048576.0))
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            try:
                bad = zf.testzip()
            except Exception as e:     # noqa: BLE001
                bad = "异常：%r" % (str(e)[:80],)
            if bad:
                add("bad", "ZIP 完整性", "CRC 校验失败：%s" % bad)
            else:
                add("ok", "ZIP 完整性", "CRC 校验通过")
            nset = set(names)
            if "SeerPeakClient.exe" in nset:
                add("ok", "主程序", "SeerPeakClient.exe")
            else:
                add("bad", "主程序", "缺少 SeerPeakClient.exe")
            if any(n.startswith("SeerPeakClient/") for n in names):
                add("bad", "包结构", "包含外层 SeerPeakClient/ 目录（这是完整包结构，"
                     "更新包应为根目录结构）")
            else:
                add("ok", "包结构", "根目录结构（可直接解压覆盖）")
            for need in ("_internal/python312.dll", "_internal/_socket.pyd",
                         "_internal/_ssl.pyd", "_internal/base_library.zip"):
                if need not in nset:
                    add("bad", "关键文件", "缺少 %s" % need)
                    break
            else:
                add("ok", "关键文件", "python/网络/tk 运行库齐全")
            import re as _re2
            sens = [n for n in names
                    if _re2.search(r"(^|/)(userdata|admin_cfg\.json|cred_[^/]*|"
                                   r"init_\d+\.bin|client_settings\.json|"
                                   r"token[^/]*\.(json|bin|txt|dat|log))(/|$)"
                                   r"|.*\.log$", n)]
            if sens:
                add("bad", "敏感文件", "包含 %d 个用户/日志文件，如 %s"
                     % (len(sens), ", ".join(sens[:3])))
            else:
                add("ok", "敏感文件", "未发现 userdata/日志/凭据文件")
            if len(names) < 200:
                add("warn", "文件数量", "仅 %d 个文件，疑似不完整" % len(names))
            else:
                add("ok", "文件数量", "%d 个文件" % len(names))
            # 包内构建信息（新版本 build_client 会写入 pack_meta.json）
            try:
                meta = json.loads(zf.read("pack_meta.json").decode("utf-8"))
                mv = str(meta.get("version") or "")
                if mv == ver:
                    add("ok", "包内版本", "pack_meta.json version=%s" % mv)
                else:
                    add("bad", "包内版本", "包内 version=%s 与发布版本 %s 不一致" % (mv, ver))
            except KeyError:
                add("warn", "包内版本", "包内无 pack_meta.json（旧包），无法自动核对版本")
            except Exception as e:     # noqa: BLE001
                add("warn", "包内版本", "读取失败：%r" % (str(e)[:80],))
    except zipfile.BadZipFile:
        add("bad", "ZIP 完整性", "不是有效的 zip 文件")
        return False, checks
    # 完整包（手动分发用）
    full = os.path.join(dist, "SeerPeakClient-v%s.zip" % ver)
    if os.path.isfile(full):
        fsha = hashlib.sha256(open(full, "rb").read()).hexdigest().upper()
        add("ok", "完整包", "%s（SHA %s…）" % (os.path.basename(full), fsha[:16]))
    else:
        add("warn", "完整包", "未找到完整包 SeerPeakClient-v%s.zip（新用户手动安装用）"
             % ver)
    # 本地 version.json 一致性（sha 由 build_client 写入）
    try:
        vj = _load_json(os.path.join(dist, "version.json"), {}) or {}
        zsha = hashlib.sha256(open(zip_path, "rb").read()).hexdigest().upper()
        if vj.get("version") and str(vj.get("version")) != ver:
            add("warn", "本地 version.json", "version=%s 与发布版本 %s 不同（可能旧文件）"
                 % (vj.get("version"), ver))
        elif vj.get("sha256") and str(vj.get("sha256")).upper() != zsha:
            add("warn", "本地 version.json", "sha256 与更新包不一致（重新打包后未更新）")
        else:
            add("ok", "本地 version.json", "版本/SHA 与更新包一致")
    except Exception as e:             # noqa: BLE001
        add("warn", "本地 version.json", "读取失败：%r" % (str(e)[:80],))
    ok = not any(c[0] == "bad" for c in checks)
    return ok, checks


def publish_update(cfg, version, notes, zip_path=None):
    """上传更新包 + version.json 到更新桶，并回写发布信息（指标页的最新版本随之联动）。"""
    ver = str(version or "").strip().lstrip("vV")
    if not ver:
        return None, "版本号不能为空"
    _ok, _checks = validate_update_package(ver, zip_path)
    global LAST_PUBLISH
    LAST_PUBLISH = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "version": ver, "ok": _ok, "checks": _checks,
                    "msg": ("校验通过，已发布" if _ok else "校验未通过，已阻止发布")}
    if not _ok:
        _bad = [c for c in _checks if c[0] == "bad"]
        return None, "发布前校验未通过：" + "；".join(
            "%s %s" % (c[1], c[2]) for c in _bad)
    dist = os.path.join(WORK, "dist")
    if not zip_path:
        zip_path = os.path.join(dist, "SeerPeakClient-v%s-update.zip" % ver)
    zip_path = os.path.abspath(zip_path)
    if not os.path.isfile(zip_path):
        return None, "找不到更新包：%s" % zip_path
    data = open(zip_path, "rb").read()
    sha = hashlib.sha256(data).hexdigest().upper()
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    name = os.path.basename(zip_path)
    try:
        _oss_put(cfg, bucket, endpoint, prefix + name, data, "application/zip")
        meta = {"version": ver, "zip": name, "sha256": sha, "size": len(data),
                "notes": notes or "", "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        _oss_put(cfg, bucket, endpoint, prefix + "version.json",
                 json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        return None, "上传失败：%r" % (str(e)[:200],)
    # 本地镜像 version.json
    try:
        open(os.path.join(dist, "version.json"), "w", encoding="utf-8").write(
            json.dumps(meta, ensure_ascii=False, indent=1))
    except Exception:                  # noqa: BLE001
        pass
    rel = _load_json(RELEASE_PATH, dict(DEFAULT_RELEASE))
    full = os.path.join(dist, "SeerPeakClient-v%s.zip" % ver)
    full_sha = rel.get("sha256") or ""
    if os.path.isfile(full):
        full_sha = hashlib.sha256(open(full, "rb").read()).hexdigest().upper()
    update_url = "https://%s.%s/%sversion.json" % (bucket, endpoint, prefix)
    rel.update({"version": ver, "update_url": update_url, "notes": notes or "",
                "sha256": full_sha, "update_sha256": sha,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "last_publish": {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                 "version": ver, "zip": name, "size": len(data),
                                 "sha256": sha, "ok": True}})
    _save_json(RELEASE_PATH, rel)
    try:
        _h = _load_json_raw(RELEASE_HISTORY_PATH, [])
        if not isinstance(_h, list):
            _h = []
        _h.append({"ts": rel["updated_at"], "version": ver,
                   "sha256": sha, "size": len(data),
                   "notes": notes or ""})
        _save_json(RELEASE_HISTORY_PATH, _h[-300:])
    except Exception:                  # noqa: BLE001
        pass
    LAST_PUBLISH.update({"ts": rel["updated_at"], "version": ver, "ok": True,
                         "msg": "已发布 v%s（%.1f MB, SHA %s…）"
                                % (ver, len(data) / 1048576.0, sha[:16])})
    return rel, ""


DIST_PATH = os.path.join(WORK, "admin_dist.json")


def _load_dist():
    d = _load_json(DIST_PATH, {})
    if not isinstance(d, dict):
        d = {}
    cfg = d.setdefault("cfg", {})
    try:
        cfg.setdefault("price_new", 3.0)
        cfg.setdefault("price_active", 2.0)
        cfg.setdefault("active_min_games", 3)
    except Exception:                  # noqa: BLE001
        pass
    cfg.setdefault("promo_url", "")
    cfg.setdefault("xhs_name", "")
    cfg.setdefault("xhs_url", "")
    try:
        cfg.setdefault("min_games", 3)
        cfg.setdefault("mid_per_code", 1)
        cfg.setdefault("daily_cap", 3)
        cfg.setdefault("delay_days", 1)
        cfg.setdefault("min_3v3", 3)
        cfg.setdefault("min_6v6", 2)
        cfg.setdefault("max_level", 3)
        cfg.setdefault("l2_new_pct", 0.3)
        cfg.setdefault("l2_active_pct", 0.2)
        cfg.setdefault("l3_new_pct", 0.1)
        cfg.setdefault("l3_active_pct", 0.05)
    except Exception:                  # noqa: BLE001
        pass
    d.setdefault("items", [])
    d.setdefault("paid", [])
    return d


def _save_dist(d):
    _save_json(DIST_PATH, d)


def _dist_promo_url(d):
    u = str((d.get("cfg") or {}).get("promo_url") or "").strip()
    if u:
        return u
    rel = _load_json(RELEASE_PATH, {}) or {}
    return str(rel.get("lanzou_url") or "").strip()


def _dist_week_ago():
    return time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))


RISK_PATH = os.path.join(WORK, "admin_risk.json")


def _load_risk():
    r = _load_json(RISK_PATH, {})
    if not isinstance(r, dict):
        r = {}
    r.setdefault("exclude", [])
    r.setdefault("updated", "")
    return r


def _save_risk(r):
    _save_json(RISK_PATH, r)


def _dist_mode_counts(data):
    """按 UID 统计 3v3 / 6v6 对局数。"""
    out = {}
    for b in (data.get("battles") or []):
        try:
            uid = str(b.get("uid") or "")
            mode = int(b.get("mode") or 0)
        except (TypeError, ValueError):
            continue
        if not uid:
            continue
        d = out.setdefault(uid, {"3v3": 0, "6v6": 0})
        if mode == 1:
            d["3v3"] += 1
        elif mode == 2:
            d["6v6"] += 1
    return out


def _dist_eligibility(data):
    """按风控规则判定每个推广码的合格新用户 / 可疑 / 观察期账号。"""
    d = _load_dist()
    cfg = d.get("cfg") or {}
    try:
        min_games = int(cfg.get("min_games") or 3)
    except Exception:                  # noqa: BLE001
        min_games = 3
    try:
        min_3v3 = int(cfg.get("min_3v3") or 3)
    except Exception:                  # noqa: BLE001
        min_3v3 = 3
    try:
        min_6v6 = int(cfg.get("min_6v6") or 2)
    except Exception:                  # noqa: BLE001
        min_6v6 = 2
    mode_counts = _dist_mode_counts(data)
    try:
        mid_per_code = int(cfg.get("mid_per_code") or 1)
    except Exception:                  # noqa: BLE001
        mid_per_code = 1
    try:
        daily_cap = int(cfg.get("daily_cap") or 3)
    except Exception:                  # noqa: BLE001
        daily_cap = 3
    try:
        delay_days = int(cfg.get("delay_days") or 1)
    except Exception:                  # noqa: BLE001
        delay_days = 1
    try:
        exclude = set(str(x).strip() for x in (_load_risk().get("exclude") or []))
    except Exception:                  # noqa: BLE001
        exclude = set()
    accounts = data.get("accounts") or {}
    cutoff = time.strftime("%Y-%m-%d",
                           time.localtime(time.time() - delay_days * 86400))
    by_code = {}
    for uid, acc in accounts.items():
        code = str(acc.get("invite") or "").strip().upper()
        if code:
            by_code.setdefault(code, []).append(uid)
    mid_groups = {}
    for uid, acc in accounts.items():
        mids = list(acc.get("mids") or [])
        if acc.get("mid"):
            mids.append(acc["mid"])
        for m in set(mids):
            if m:
                mid_groups.setdefault(m, set()).add(uid)
    eligible, suspicious, pending = {}, [], []
    for code, uids in by_code.items():
        inv_uid = _decode_invite(code)
        inv = accounts.get(str(inv_uid)) if inv_uid else None
        inv_mids = set()
        if inv:
            inv_mids = set(inv.get("mids") or [])
            if inv.get("mid"):
                inv_mids.add(inv["mid"])
        seen_mid, day_cnt = {}, {}
        ok = []
        for uid in uids:
            acc = accounts.get(uid) or {}
            games = int(acc.get("games") or 0)
            mid = str(acc.get("mid") or "")
            first = str(acc.get("first") or "")
            reason = ""
            if uid in exclude:
                reason = "人工排除"
            elif games < min_games:
                reason = "对局不足(%d<%d)" % (games, min_games)
            elif (mode_counts.get(uid) or {}).get("3v3", 0) < min_3v3:
                reason = "3v3不足(%d<%d)" % (
                    (mode_counts.get(uid) or {}).get("3v3", 0), min_3v3)
            elif (mode_counts.get(uid) or {}).get("6v6", 0) < min_6v6:
                reason = "6v6不足(%d<%d)" % (
                    (mode_counts.get(uid) or {}).get("6v6", 0), min_6v6)
            elif int(acc.get("sig_bad_n") or 0) > 0:
                reason = "签名校验失败(疑似伪造)"
            elif int(acc.get("sig_ok_n") or 0) == 0:
                reason = "无签名(旧版/伪造)"
            elif not mid:
                reason = "无机器指纹(旧版客户端)"
            elif _decode_invite(code) == int(uid or 0):
                reason = "自己邀请自己(同UID)"
            elif mid in inv_mids:
                reason = "与推广人同机器(自邀)"
            elif seen_mid.get(mid, 0) >= mid_per_code:
                reason = "同一机器超限"
            elif first and first > cutoff:
                reason = "观察期未满(%d天)" % delay_days
            elif day_cnt.get(first, 0) >= daily_cap:
                reason = "单日新增超限(%d)" % daily_cap
            if reason:
                if reason.startswith("观察期"):
                    pending.append({"uid": uid, "code": code, "reason": reason})
                else:
                    suspicious.append({"uid": uid, "code": code, "reason": reason})
                continue
            seen_mid[mid] = seen_mid.get(mid, 0) + 1
            day_cnt[first] = day_cnt.get(first, 0) + 1
            ok.append(uid)
        eligible[code] = ok
    return {"eligible": eligible, "suspicious": suspicious,
            "pending": pending, "mid_groups": mid_groups,
            "accounts": accounts,
            "cfg": {"min_games": min_games, "mid_per_code": mid_per_code,
                    "daily_cap": daily_cap, "delay_days": delay_days,
                    "min_3v3": min_3v3, "min_6v6": min_6v6}}

def _dist_code_owner(code, accounts=None):
    """推广码 -> 推广人 UID（优先 decode，其次后台登记 owner_uid）。"""
    code = str(code or "").strip().upper()
    if not code:
        return None
    uid = _decode_invite(code)
    if uid:
        return str(uid)
    for it in (_load_dist().get("items") or []):
        if str(it.get("code") or "").strip().upper() == code:
            owner = it.get("owner_uid")
            if owner:
                return str(owner)
    return None


def _dist_multi_stats(data):
    """计算 L1/L2/L3 合格人数（防同机、防环、逐级要求中间人合格）。"""
    cfg = (_load_dist().get("cfg") or {})
    try:
        max_level = max(1, min(3, int(cfg.get("max_level") or 3)))
    except (TypeError, ValueError):
        max_level = 3
    try:
        l2_new = float(cfg.get("l2_new_pct") or 0.3)
        l2_act = float(cfg.get("l2_active_pct") or 0.2)
        l3_new = float(cfg.get("l3_new_pct") or 0.1)
        l3_act = float(cfg.get("l3_active_pct") or 0.05)
    except (TypeError, ValueError):
        l2_new, l2_act, l3_new, l3_act = 0.3, 0.2, 0.1, 0.05
    accounts = data.get("accounts") or {}
    el = _dist_eligibility(data)
    eligible = el.get("eligible") or {}
    qualified = set()
    for _uids in eligible.values():
        qualified.update(str(u) for u in _uids)
    children = {}
    for code, uids in eligible.items():
        owner = _dist_code_owner(code, accounts)
        if not owner:
            continue
        children.setdefault(owner, []).extend(str(u) for u in uids)

    def _mids(uid):
        a = accounts.get(str(uid)) or {}
        m = set(a.get("mids") or [])
        if a.get("mid"):
            m.add(a["mid"])
        return m

    def _active(uid):
        a = accounts.get(str(uid)) or {}
        return str(a.get("last") or "")[:10] >= week_ago

    def _first_week(uid):
        a = accounts.get(str(uid)) or {}
        return str(a.get("first") or "")[:10] >= week_ago

    week_ago = time.strftime("%Y-%m-%d",
                             time.localtime(time.time() - 7 * 86400))
    per = {}
    for code in eligible.keys():
        owner = _dist_code_owner(code, accounts)
        if not owner:
            continue
        base = per.setdefault(code, {
            "direct": 0, "l2": 0, "l3": 0, "qualified": 0,
            "direct_active": 0, "l2_active": 0, "l3_active": 0,
            "week_new": 0, "last": "", "owner": owner,
        })
        direct = set(eligible.get(code) or [])
        direct.discard(owner)
        inv_mids = _mids(owner)
        direct = {u for u in direct if not (_mids(u) & inv_mids)}
        l2 = set()
        if max_level >= 2:
            for b in direct:
                for c in children.get(str(b), []):
                    c = str(c)
                    if c == owner or c in direct or c in l2:
                        continue
                    if _mids(c) & inv_mids:
                        continue
                    l2.add(c)
        l3 = set()
        if max_level >= 3:
            for c in l2:
                for d in children.get(str(c), []):
                    d = str(d)
                    if d == owner or d in direct or d in l2 or d in l3:
                        continue
                    if _mids(d) & inv_mids:
                        continue
                    l3.add(d)
        base["direct"] = len(direct)
        base["l2"] = len(l2) if max_level >= 2 else 0
        base["l3"] = len(l3) if max_level >= 3 else 0
        base["qualified"] = len(direct) + base["l2"] + base["l3"]
        base["direct_active"] = sum(1 for u in direct if _active(u))
        base["l2_active"] = sum(1 for u in l2 if _active(u))
        base["l3_active"] = sum(1 for u in l3 if _active(u))
        base["week_new"] = sum(1 for u in (direct | l2 | l3) if _first_week(u))
        base["last"] = max((str((accounts.get(u) or {}).get("last") or "")
                            for u in (direct | l2 | l3)), default="")
    return {"per": per,
            "cfg": {"max_level": max_level, "l2_new_pct": l2_new,
                    "l2_active_pct": l2_act, "l3_new_pct": l3_new,
                    "l3_active_pct": l3_act}}


def _dist_account_stats(data):
    """按推广码聚合（只统计通过风控的合格账号）。"""
    d = _load_dist()
    cfg = d.get("cfg") or {}
    try:
        amin = int(cfg.get("active_min_games") or 3)
    except Exception:                  # noqa: BLE001
        amin = 3
    week_ago = _dist_week_ago()
    el = _dist_eligibility(data)
    accounts = data.get("accounts") or {}
    per = {}
    for code, uids in (el.get("eligible") or {}).items():
        r = per.setdefault(code, {"users": 0, "valid_new": 0, "week_new": 0,
                                  "active": 0, "games": 0, "last": "",
                                  "bound": 0, "qualified": 0, "pending": 0})
        for uid in uids:
            acc = accounts.get(uid) or {}
            games = int(acc.get("games") or 0)
            last = str(acc.get("last") or "")
            first = str(acc.get("first") or "")
            r["users"] += 1
            r["games"] += games
            if last > r["last"]:
                r["last"] = last
            if games >= 1:
                r["valid_new"] += 1
                if first and first >= week_ago:
                    r["week_new"] += 1
            if games >= amin and last[:10] >= week_ago:
                r["active"] += 1
    # 已绑定（含未合格）与待完成
    for uid, acc in accounts.items():
        code = str(acc.get("invite") or "").strip().upper()
        if not code:
            continue
        r = per.setdefault(code, {"users": 0, "valid_new": 0, "week_new": 0,
                                  "active": 0, "games": 0, "last": "",
                                  "bound": 0, "qualified": 0, "pending": 0})
        r["bound"] += 1
    for code, r in per.items():
        r["qualified"] = int(r.get("users") or 0)
        r["pending"] = max(0, int(r.get("bound") or 0) - r["qualified"])
    return per


def _publish_promo(cfg, d):
    """发布 seer/promo.json（客户端展示小红书等自媒体入口）。"""
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    cfg_d = d.setdefault("cfg", {})
    data = {"xhs_name": str(cfg_d.get("xhs_name") or "").strip(),
            "xhs_url": str(cfg_d.get("xhs_url") or "").strip(),
            "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        _oss_put(cfg, bucket, endpoint, prefix + "promo.json",
                 json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        cfg_d["promo_publish_msg"] = "发布失败：%s" % (str(e)[:160],)
        return False
    cfg_d["promo_published"] = data["updated"]
    cfg_d["promo_publish_msg"] = "已发布（小红书：%s）" % (data["xhs_name"] or "空")
    return True


def _promo_oss_url(cfg=None):
    cfg = cfg or load_cfg()
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    return "https://%s.%s/%spromo.json" % (bucket, endpoint, prefix)


def _invites_oss_url(cfg=None):
    cfg = cfg or load_cfg()
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    return "https://%s.%s/%sinvites.json" % (bucket, endpoint, prefix)


def _build_promo_stats(data):
    d = _load_dist()
    cfg = d.get("cfg") or {}
    per = _dist_account_stats(data)
    try:
        multi = _dist_multi_stats(data).get("per") or {}
    except Exception:              # noqa: BLE001
        multi = {}
    try:
        m3 = int(cfg.get("min_3v3") or 3)
    except (TypeError, ValueError):
        m3 = 3
    try:
        m6 = int(cfg.get("min_6v6") or 2)
    except (TypeError, ValueError):
        m6 = 2
    codes = {}
    for code, st in per.items():
        _m = multi.get(code) or {}
        codes[str(code)] = {
            "bound": int(st.get("bound") or 0),
            "qualified": int(_m.get("qualified") or st.get("qualified")
                             or st.get("users") or 0),
            "direct": int(_m.get("direct") or 0),
            "l2": int(_m.get("l2") or 0),
            "l3": int(_m.get("l3") or 0),
            "week_new": int(_m.get("week_new") or st.get("week_new") or 0),
            "pending": max(0, int(st.get("bound") or 0)
                           - int(_m.get("qualified") or st.get("qualified") or 0)),
            "last": str(_m.get("last") or st.get("last") or ""),
        }
    return {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "min_3v3": m3, "min_6v6": m6, "codes": codes}


def _build_env_status(data):
    """公开给客户端的环境状态（只含 env_id/状态/统计，不含账号/明文指纹）。"""
    env = _build_environments(data)
    envs = {}
    for r in env.get("rows") or []:
        envs[r["env_id"]] = {
            "level": r.get("level") or "unknown",
            "label": r.get("label") or "未知",
            "accounts": len(r.get("accounts") or []),
            "games": int(r.get("games") or 0),
            "rejects": int(r.get("rejects_total") or 0),
            "anomalies": int(r.get("anomalies") or 0),
        }
    return {"updated": env.get("updated") or "",
            "counts": env.get("counts") or {},
            "envs": envs}


def _publish_env_status(cfg, d, data):
    """发布 seer/env_status.json，供客户端启动预检。"""
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    payload = _build_env_status(data)
    cfg_d = d.setdefault("cfg", {})
    try:
        _oss_put(cfg, bucket, endpoint, prefix + "env_status.json",
                 json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        cfg_d["env_publish_msg"] = "发布失败：%s" % (str(e)[:160],)
        return False
    cfg_d["env_published"] = payload["updated"]
    cfg_d["env_publish_msg"] = "已发布 %d 个环境状态" % len(payload["envs"])
    return True


def _publish_promo_stats(cfg, d, data):
    """发布 seer/promo_stats.json，供客户端显示推广人数。"""
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    stats = _build_promo_stats(data)
    cfg_d = d.setdefault("cfg", {})
    try:
        _oss_put(cfg, bucket, endpoint, prefix + "promo_stats.json",
                 json.dumps(stats, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        cfg_d["stats_publish_msg"] = "发布失败：%s" % (str(e)[:160],)
        return False
    cfg_d["stats_published"] = stats["updated"]
    cfg_d["stats_publish_msg"] = "已发布 %d 个推广码统计" % len(stats["codes"])
    return True


def _publish_invites(cfg, d):
    """把有效推广码写入 OSS seer/invites.json（对象 ACL public-read）。"""
    bucket = (cfg.get("update_bucket") or "seer-peak-2026").strip()
    endpoint = (cfg.get("update_endpoint") or "oss-cn-beijing.aliyuncs.com").strip()
    prefix = (cfg.get("update_prefix") or "seer/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    codes = {}
    for it in (d.get("items") or []):
        code = str(it.get("code") or "").strip().upper()
        if code:
            codes[code] = str(it.get("name") or "")
    data = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "codes": codes}
    cfg_d = d.setdefault("cfg", {})
    try:
        _oss_put(cfg, bucket, endpoint, prefix + "invites.json",
                 json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"),
                 "application/json; charset=utf-8")
    except Exception as e:             # noqa: BLE001
        cfg_d["codes_publish_msg"] = "发布失败：%s" % (str(e)[:160],)
        return False
    cfg_d["codes_published"] = data["updated"]
    cfg_d["codes_publish_msg"] = "已发布 %d 个推广码" % len(codes)
    return True

def _decode_invite(code):
    """解析客户端自助生成的推广码（J+base32(uid,7)+2位校验），失败返回 None。"""
    import zlib
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    c = str(code or "").strip().upper()
    if len(c) != 10 or not c.startswith("J"):
        return None
    body, chk = c[1:8], c[8:10]
    uid = 0
    try:
        for ch in body:
            uid = uid * 32 + alphabet.index(ch)
    except ValueError:
        return None
    if uid <= 0:
        return None
    crc = zlib.crc32(("JKSEER:%d" % uid).encode("utf-8")) % 1024
    exp = alphabet[crc % 32] + alphabet[(crc // 32) % 32]
    return uid if chk == exp else None


def _make_invite(uid):
    """由 UID 生成客户端同款推广码（J+base32(uid,7)+2位校验）。"""
    import zlib
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return ""
    if uid <= 0:
        return ""
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    num, body = uid, []
    for _ in range(7):
        body.append(alphabet[num % 32])
        num //= 32
    if num:
        return ""
    crc = zlib.crc32(("JKSEER:%d" % uid).encode("utf-8")) % 1024
    chk = alphabet[crc % 32] + alphabet[(crc // 32) % 32]
    return "J" + "".join(reversed(body)) + chk


def _xlsx_bytes(sheets):
    """最小 xlsx 生成（纯标准库）：sheets=[(名称, [[单元格...], ...]), ...]"""
    import zipfile as _zf
    import io as _io

    def _col(i):
        s2 = ""
        while i:
            i, r = divmod(i - 1, 26)
            s2 = chr(65 + r) + s2
        return s2

    def _esc(v):
        return (str(v if v is not None else "")
                .replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    def _sheet_xml(rows):
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
        for ri, row in enumerate(rows, 1):
            out.append('<row r="%d">' % ri)
            for ci, val in enumerate(row, 1):
                out.append('<c r="%s%d" t="inlineStr"><is><t>%s</t></is></c>'
                           % (_col(ci), ri, _esc(val)))
            out.append('</row>')
        out.append('</sheetData></worksheet>')
        return "".join(out)

    buf = _io.BytesIO()
    overrides = []
    wb_sheets = []
    rels = []
    with _zf.ZipFile(buf, "w", _zf.ZIP_DEFLATED) as z:
        for i, (name, rows) in enumerate(sheets, 1):
            nm = re.sub(r"[\\/\[\]:*?]", "_", str(name or ("Sheet%d" % i)))[:31]
            wb_sheets.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>'
                             % (_esc(nm), i, i))
            rels.append('<Relationship Id="rId%d" '
                        'Type="http://schemas.openxmlformats.org/officeDocument/'
                        '2006/relationships/worksheet" Target="worksheets/'
                        'sheet%d.xml"/>' % (i, i))
            overrides.append('<Override PartName="/xl/worksheets/sheet%d.xml" '
                             'ContentType="application/vnd.openxmlformats-'
                             'officedocument.spreadsheetml.worksheet+xml"/>' % i)
            z.writestr("xl/worksheets/sheet%d.xml" % i, _sheet_xml(rows))
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
                   'package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
                   'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   + "".join(overrides) + '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships"><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
                   '2006/main" xmlns:r="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships"><sheets>'
                   + "".join(wb_sheets) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships">' + "".join(rels) + '</Relationships>')
    return buf.getvalue()


def _export_excel(data, q):
    notes = _load_notes()
    sheets = []
    # 账号
    rows = [["UID", "版本", "对局", "胜", "负", "胜率", "异常", "未开战",
             "匹配被拒", "断线", "最近", "标签", "备注"]]
    for a in sorted((data.get("accounts") or {}).values(),
                    key=lambda x: -x.get("games", 0)):
        uid = str(a.get("uid") or "")
        nt = notes.get(uid) or {}
        rows.append([uid, a.get("version") or "", a.get("games") or 0,
                     a.get("wins") or 0, a.get("losses") or 0,
                     _pct(a.get("wins") or 0, a.get("games") or 0),
                     a.get("abnormal") or 0, a.get("not_started") or 0,
                     a.get("match_reject") or 0, a.get("disconnect") or 0,
                     a.get("last") or "", nt.get("tag") or "",
                     nt.get("note") or ""])
    sheets.append(("账号", rows))
    # 对局
    rows = [["时间", "UID", "模式", "版本", "回合", "耗时", "结果", "结束原因"]]
    for b in _filter_battles(data, q or {})[:5000]:
        rows.append([b.get("ts") or "", b.get("uid") or "", b.get("mode") or "",
                     b.get("version") or "", b.get("rounds") or 0,
                     b.get("dur") or 0, b.get("result") or "",
                     b.get("reason") if b.get("reason") is not None else ""])
    sheets.append(("对局", rows))
    # 异常
    rows = [["时间", "UID", "类型", "版本", "内容"]]
    for e in (data.get("events") or [])[:5000]:
        rows.append([e.get("ts") or "", e.get("uid") or "", e.get("type") or "",
                     e.get("version") or "", str(e.get("line") or "")[:300]])
    sheets.append(("异常", rows))
    # 反馈
    rows = [["ID", "时间", "UID", "版本", "分类", "内容", "状态"]]
    for it in _load_feedback():
        rows.append([it.get("id") or "", it.get("ts") or "", it.get("uid") or "",
                     it.get("version") or "", it.get("category") or "",
                     it.get("content") or "", it.get("status") or ""])
    sheets.append(("反馈", rows))
    return _xlsx_bytes(sheets)


# ---------------------------------------------------------------- HTTP
def _build_backup_zip():
    """打包后台数据（配置/发布/笔记/分销/风控/操作日志/解析缓存）。"""
    import io as _io
    buf = _io.BytesIO()
    names = ("admin_cfg.json", "admin_release.json", "admin_notes.json",
             "admin_dist.json", "admin_risk.json", "admin_ops.log",
             "admin_release_history.json")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in names:
            fp = os.path.join(WORK, fn)
            if os.path.isfile(fp):
                z.write(fp, fn)
        if os.path.isfile(PARSED_PATH):
            z.write(PARSED_PATH, "parsed.json")
        try:
            for fn in os.listdir(CACHE_DIR):
                fp = os.path.join(CACHE_DIR, fn)
                if (fn.endswith(".json") and fn not in ("parsed.json",)
                        and os.path.isfile(fp)):
                    z.writestr("cache/" + fn, open(fp, "rb").read())
        except Exception:              # noqa: BLE001
            pass
    return buf.getvalue()


def _restore_from_zip(data):
    """从备份 zip 恢复（白名单）。返回 (ok, msg)。"""
    import io as _io
    try:
        z = zipfile.ZipFile(_io.BytesIO(data))
    except Exception as e:             # noqa: BLE001
        return False, "不是有效 zip：%s" % (str(e)[:80],)
    allow = {"admin_cfg.json", "admin_release.json", "admin_notes.json",
             "admin_dist.json", "admin_risk.json", "admin_ops.log",
             "admin_release_history.json"}
    n = 0
    try:
        for name in z.namelist():
            if name == "parsed.json":
                open(PARSED_PATH, "wb").write(z.read(name))
                n += 1
            elif name in allow:
                open(os.path.join(WORK, name), "wb").write(z.read(name))
                n += 1
            elif name.startswith("cache/") and name.endswith(".json"):
                base = os.path.basename(name)
                if base != "parsed.json":
                    open(os.path.join(CACHE_DIR, base), "wb").write(z.read(name))
                    n += 1
    except Exception as e:             # noqa: BLE001
        return False, "恢复失败：%s" % (str(e)[:100],)
    return True, "已恢复 %d 个文件" % n


class Handler(BaseHTTPRequestHandler):
    cfg = None
    data = {"files": {}, "accounts": {}, "battles": [], "events": [], "ts": 0,
            "last_sync": ""}

    def log_message(self, *_a):
        pass

    def _send(self, payload, ctype="text/html; charset=utf-8", code=200, extra=None):
        try:
            if (len(payload) > 2048 and ctype.startswith("text/html")
                    and "gzip" in (self.headers.get("Accept-Encoding") or "")):
                import gzip as _gz
                payload = _gz.compress(payload, 6)
                extra = dict(extra or {})
                extra["Content-Encoding"] = "gzip"
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)
        except Exception:              # noqa: BLE001
            pass

    def _redirect(self, to):
        self._send(b"", code=302, extra={"Location": to})

    
    def _csv(self, header, rows):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        for r in rows:
            w.writerow(r)
        data = buf.getvalue().encode("utf-8-sig")
        self._send(data, "text/csv; charset=utf-8",
                   extra={"Content-Disposition":
                          'attachment; filename="export.csv"'})

    def _json(self, payload, code=200):
        self._send(json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", code=code)

    def _run_sync(self):
        _t0 = time.time()
        n, err = sync_from_oss(self.cfg)
        _record_sync(time.time() - _t0, n, err)
        try:
            _fb_new = sync_feedback(self.cfg)
        except Exception:              # noqa: BLE001
            _fb_new = []
        try:
            cleanup_logs(self.cfg)
        except Exception:              # noqa: BLE001
            pass
        dur = round(time.time() - _t0, 2)
        msg = ("同步完成：新增 %d 个日志包、%d 条反馈（耗时 %.2fs）"
               % (n, len(_fb_new), dur)) if not err else str(err)
        if not err:
            with LOCK:
                Handler.data = parse_cache()
            for _fn in (_publish_promo_stats, _publish_env_status,
                        _publish_cooldown_clear):
                try:
                    _fn(self.cfg, _load_dist(), Handler.data)
                except Exception:      # noqa: BLE001
                    pass
            try:
                _record_alerts(_alerts(Handler.data))
            except Exception:          # noqa: BLE001
                pass
        return {"ok": not bool(err), "msg": msg, "added": n,
                "feedback": len(_fb_new), "dur": dur}

    def _ui_redirect_url(self, path, q):
        base = os.environ.get("ADMIN_UI_BASE", "http://127.0.0.1:3300").rstrip("/")
        if path in ("", "/", "/square", "/square/"):
            return base + "/"
        if path == "/account":
            uid = (q.get("uid") or [""])[0].strip()
            return (base + "/accounts/" + uid) if uid else (base + "/accounts")
        return base + path

    def do_GET(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if path == "/api/admin/sync":
            self._json(self._run_sync())
            return
        if path.startswith("/api/admin/"):
            try:
                payload = _api_admin(self.data, path, q)
            except Exception as _e:    # noqa: BLE001
                payload = {"error": repr(_e)[:300]}
            self._json(payload)
            return
        if path == "/api/stats":
            self._json(self.data)
            return
        if path == "/sync":
            res = self._run_sync()
            if (q.get("json") or [""])[0] == "1":
                self._json(res)
            else:
                self._redirect(self._ui_redirect_url("/", {}))
            return
        if path == "/testpush":
            _ok = _push_alert("warn", "测试推送：后台告警通道正常")
            _msg = "推送成功" if _ok else "推送失败（检查 Webhook 地址/模板）"
            self._json({"ok": bool(_ok), "msg": _msg})
            return
        if path == "/testconn":
            oss = OSS(self.cfg)
            try:
                body = oss.list_page("logs/")
                n = len(re.findall(r"<Key>", body.decode("utf-8", "replace")))
                self._json({"ok": True, "msg": "连接成功：桶内 logs/ 共 %d 个文件" % n, "count": n})
            except Exception as e:     # noqa: BLE001
                self._json({"ok": False, "msg": "连接失败：%r" % (str(e)[:200],)})
            return
        if path == "/guide_raw":
            try:
                with open(GUIDE_PATH, encoding="utf-8") as fh:
                    _txt = fh.read()
            except OSError:
                _txt = "指引文件缺失"
            self._send(_txt.encode("utf-8"), "text/markdown; charset=utf-8")
            return
        if path == "/dl":
            name = (q.get("f") or [""])[0]
            fp = os.path.join(LOG_DIR, os.path.basename(name))
            if os.path.isfile(fp):
                self._send(open(fp, "rb").read(), "application/zip",
                           extra={"Content-Disposition":
                                  'attachment; filename="%s"' % os.path.basename(fp)})
            else:
                self._send(b"not found", code=404)
            return
        if path == "/export":
            typ = (q.get("type") or ["battles"])[0]
            if typ == "backup":
                _body = _build_backup_zip()
                self._send(
                    _body, "application/zip",
                    extra={"Content-Disposition":
                           'attachment; filename="jikun-backup-%s.zip"'
                           % time.strftime("%Y%m%d-%H%M")})
            elif typ == "events":
                _uid = (q.get("uid") or [""])[0].strip()
                _ty = (q.get("etype") or [""])[0].strip()
                rows = []
                for e in (self.data.get("events") or []):
                    if _uid and _uid not in str(e.get("uid") or ""):
                        continue
                    if _ty and _ty != (e.get("type") or ""):
                        continue
                    rows.append([e.get("ts"), e.get("uid"), e.get("type"),
                                 e.get("version"), str(e.get("line") or "")[:300]])
                self._csv(["时间", "UID", "类型", "版本", "内容"], rows)
            elif typ == "excel":
                body = _export_excel(self.data, q)
                fname = "jikun-data-%s.xlsx" % time.strftime("%Y%m%d-%H%M")
                self._send(
                    body,
                    "application/vnd.openxmlformats-officedocument"
                    ".spreadsheetml.sheet",
                    extra={"Content-Disposition":
                           'attachment; filename="%s"' % fname})
            elif typ == "feedback":
                items = _load_feedback()
                rows = [[x.get("id"), x.get("ts"), x.get("uid"),
                         x.get("version"), x.get("category"), x.get("content"),
                         x.get("status")] for x in items]
                self._csv(["ID", "时间", "UID", "版本", "分类", "内容", "状态"],
                          rows)
            elif typ == "file_events":
                fname = (q.get("f") or [""])[0]
                one = (self.data.get("files") or {}).get(fname) or {}
                rows = [[e.get("ts"), e.get("type"), e.get("line")]
                        for e in (one.get("events") or [])]
                self._csv(["时间", "类型", "内容"], rows)
            elif typ == "accounts":
                rows = [[a.get("uid"), a.get("version"), a.get("games"),
                         a.get("wins"), a.get("losses"),
                         _pct(a.get("wins", 0), a.get("games", 0)),
                         a.get("abnormal"), a.get("not_started"),
                         a.get("match_reject"), a.get("disconnect"),
                         a.get("last")] for a in
                        (self.data.get("accounts") or {}).values()]
                self._csv(["UID", "版本", "对局", "胜", "负", "胜率", "异常",
                           "未开战", "匹配被拒", "断线", "最近"], rows)
            else:
                fi = _filter_battles(self.data, q)
                rows = [[b.get("ts"), b.get("uid"), b.get("mode"),
                         b.get("rounds"), b.get("dur"), b.get("result")]
                        for b in fi]
                self._csv(["时间", "UID", "模式", "回合", "耗时(s)", "结果"], rows)
            return
        # 旧版 HTML UI 已移除，浏览器页面访问统一重定向到新版管理后台
        self._redirect(self._ui_redirect_url(path, q))

    def do_POST(self):
        if self.path == "/api/admin/sync":
            self._json(self._run_sync())
            return
        n = int(self.headers.get("Content-Length") or 0)
        self._raw_body = self.rfile.read(n)
        raw = self._raw_body.decode("utf-8", "replace")
        q = parse_qs(raw, keep_blank_values=True)
        _tok = _cfg_token()
        _users_on = _users_enabled()
        if _users_on:
            _sess = _parse_session(self.headers.get("Cookie") or "")
            if self.path == "/login":
                _u = _verify_user((q.get("user") or [""])[0],
                                  (q.get("password") or [""])[0])
                if _u:
                    _ck = _make_session(_u["name"], _u["role"])
                    self._send(b'{"ok":true}', "application/json; charset=utf-8",
                               extra={"Set-Cookie": "dsh_user=%s; Path=/; Max-Age=604800"
                                      % _ck})
                else:
                    self._json({"ok": False, "error": "账号或密码错误"}, code=401)
                return
            if not _sess:
                self._json({"ok": False, "error": "请先登录"}, code=401)
                return
            self._user_ok = _sess
            if _sess.get("role") != "admin":
                self._json({"ok": False, "error": "只读账号不能执行操作"}, code=403)
                return
        if _tok and not _users_on:
            _cookie = self.headers.get("Cookie") or ""
            _m = re.search(r"dsh_admin=([^;]+)", _cookie)
            _supplied = (q.get("token") or [""])[0] or (_m.group(1) if _m else "")
            if _supplied != _tok:
                self._json({"ok": False, "error": "未登录或令牌错误"}, code=401)
                return
        if self.path == "/users":
            _d = _load_users()
            _act = (q.get("action") or [""])[0]
            _un = (q.get("user") or [""])[0].strip()
            if _act == "toggle":
                _d["enabled"] = not bool(_d.get("enabled"))
            elif _act == "add" and _un:
                if _find_user(_d, _un):
                    pass
                else:
                    _salt = uuid.uuid4().hex[:12]
                    _pw = (q.get("password") or [""])[0]
                    _role = (q.get("role") or ["viewer"])[0]
                    if _role not in USER_ROLES:
                        _role = "viewer"
                    _d["users"].append({
                        "user": _un, "role": _role, "salt": _salt,
                        "pw": _hash_pw(_salt, _pw),
                        "created": time.strftime("%Y-%m-%d %H:%M:%S")})
            elif _act == "del" and _un:
                _d["users"] = [x for x in _d["users"]
                               if str(x.get("user")) != _un]
            elif _act == "pw" and _un:
                _u = _find_user(_d, _un)
                _pw = (q.get("password") or [""])[0]
                if _u is not None and _pw:
                    _u["salt"] = uuid.uuid4().hex[:12]
                    _u["pw"] = _hash_pw(_u["salt"], _pw)
            _save_users(_d)
            try:
                _op("账号权限操作：%s %s" % (_act, _un))
            except Exception:              # noqa: BLE001
                pass
            self._redirect("/users")
        elif self.path == "/restore":
            _ok, _msg = (False, "缺少文件")
            try:
                _c = self.headers.get("Content-Type") or ""
                _m = re.search(r'boundary=([^;]+)', _c)
                if _m:
                    _b = ("--" + _m.group(1).strip().strip('"')).encode()
                    _parts = self._raw_body.split(_b)
                    _data = None
                    for _pt in _parts:
                        if b'filename="' in _pt:
                            _hdr, _, _d = _pt.partition(b"\r\n\r\n")
                            _data = _d.rstrip(b"\r\n--")
                            break
                    if _data:
                        _ok, _msg = _restore_from_zip(_data)
            except Exception as _e:        # noqa: BLE001
                _ok, _msg = False, "恢复异常：%s" % (str(_e)[:120],)
            try:
                _cfg = dict(self.cfg)
                _cfg["last_restore_msg"] = ("%s %s"
                                           % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                              _msg))
                save_cfg(_cfg)
                Handler.cfg = _cfg
            except Exception:              # noqa: BLE001
                pass
            if _ok:
                try:
                    Handler.data = parse_cache()
                except Exception:          # noqa: BLE001
                    pass
            _op("数据恢复：%s" % _msg)
            self._redirect("/backup")
            return
        if self.path == "/risk":
            d = _load_dist()
            risk = _load_risk()

            def _rg(k, default=""):
                return (q.get(k) or [default])[0].strip()

            _ract = _rg("action")
            if _ract == "cfg":
                cfg = d.setdefault("cfg", {})
                for _k, _dv in (("min_games", 3), ("mid_per_code", 1),
                                ("daily_cap", 3), ("delay_days", 1)):
                    try:
                        cfg[_k] = int(_rg(_k) or _dv)
                    except ValueError:
                        cfg[_k] = _dv
                _save_dist(d)
                _op("风控：更新参数")
            elif _ract == "exclude":
                _raw = _rg("exclude").replace(",", "\n")
                _uids = sorted(set(x.strip() for x in _raw.splitlines()
                                   if x.strip()))
                risk["exclude"] = _uids
                risk["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
                _save_risk(risk)
                _op("风控：更新排除名单（%d 个）" % len(_uids))
            self._redirect("/risk")
            return
        if self.path == "/batch":
            items = _load_batches()
            act = (q.get("action") or [""])[0]
            if act == "add":
                try:
                    nid = max([int(x.get("id") or 0) for x in items] or [0]) + 1
                except Exception:      # noqa: BLE001
                    nid = 1
                items.append({"id": nid,
                              "name": (q.get("name") or [""])[0].strip(),
                              "version": (q.get("version") or [""])[0].strip(),
                              "goal": (q.get("goal") or ["5"])[0].strip(),
                              "started": (q.get("started") or [""])[0].strip(),
                              "pass": (q.get("pass") or [""])[0].strip(),
                              "note": (q.get("note") or [""])[0].strip(),
                              "status": "open"})
                _op("创建测试批次：%s v%s" % ((q.get("name") or [""])[0],
                                            (q.get("version") or [""])[0]))
            elif act == "close":
                try:
                    bid = int((q.get("id") or ["0"])[0])
                except ValueError:
                    bid = 0
                for x in items:
                    if int(x.get("id") or 0) == bid:
                        x["status"] = ("closed" if x.get("status") != "closed"
                                       else "open")
                _op("切换测试批次状态：%s" % bid)
            elif act == "delete":
                try:
                    bid = int((q.get("id") or ["0"])[0])
                except ValueError:
                    bid = 0
                items = [x for x in items if int(x.get("id") or 0) != bid]
                _op("删除测试批次：%s" % bid)
            _save_batches(items)
            self._redirect("/batch")
        elif self.path == "/dist":
            d = _load_dist()

            def _g(k, default=""):
                return (q.get(k) or [default])[0].strip()

            act = _g("action")
            items = d.setdefault("items", [])
            if act == "cfg_modes":
                cfg = d.setdefault("cfg", {})
                for _k in ("min_3v3", "min_6v6", "min_games", "max_level"):
                    try:
                        cfg[_k] = int(_g(_k) or cfg.get(_k) or 3)
                    except ValueError:
                        pass
                for _k in ("l2_new_pct", "l2_active_pct",
                           "l3_new_pct", "l3_active_pct"):
                    try:
                        cfg[_k] = float(_g(_k) or cfg.get(_k) or 0.1)
                    except ValueError:
                        pass
                _op("分销：更新推广合格门槛 3v3/6v6")
            elif act == "cfg":
                cfg = d.setdefault("cfg", {})
                try:
                    cfg["price_new"] = float(_g("price_new") or 0)
                    cfg["price_active"] = float(_g("price_active") or 0)
                except ValueError:
                    pass
                try:
                    cfg["active_min_games"] = int(_g("active_min_games") or 3)
                except ValueError:
                    pass
                for _k in ("min_games", "mid_per_code", "delay_days", "daily_cap",
                           "min_3v3", "min_6v6"):
                    try:
                        cfg[_k] = int(_g(_k) or cfg.get(_k) or 3)
                    except ValueError:
                        pass
                cfg["promo_url"] = _g("promo_url")
                _op("分销：更新奖励规则")
            elif act == "add":
                code = _g("code").upper()[:16]
                if not code:
                    import random
                    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
                    for _ in range(50):
                        code = "JK" + "".join(random.choice(alphabet) for _ in range(4))
                        if code not in {str(x.get("code") or "").upper() for x in items}:
                            break
                if code and code not in {str(x.get("code") or "").upper() for x in items}:
                    items.append({"code": code, "name": _g("name") or code,
                                  "contact": _g("contact"),
                                  "owner_uid": _g("owner_uid") or None,
                                  "rate_new": _g("rate_new"),
                                  "rate_active": _g("rate_active"),
                                  "note": _g("note"),
                                  "created": time.strftime("%Y-%m-%d %H:%M")})
                    _op("分销：添加推广人 %s" % code)
            elif act == "edit":
                orig = _g("orig").upper()
                for x in items:
                    if str(x.get("code") or "").upper() == orig:
                        ncode = _g("code").upper()[:16] or orig
                        clash = any(str(y.get("code") or "").upper() == ncode
                                    and y is not x for y in items)
                        if not clash:
                            x["code"] = ncode
                        x["name"] = _g("name") or ncode
                        x["contact"] = _g("contact")
                        x["owner_uid"] = _g("owner_uid") or x.get("owner_uid")
                        x["rate_new"] = _g("rate_new")
                        x["rate_active"] = _g("rate_active")
                        x["note"] = _g("note")
                        _op("分销：编辑推广人 %s" % ncode)
                        break
            elif act == "del":
                code = _g("code").upper()
                d["items"] = [x for x in items
                              if str(x.get("code") or "").upper() != code]
                _op("分销：删除推广人 %s" % code)
            elif act == "cfg_xhs":
                cfg = d.setdefault("cfg", {})
                cfg["xhs_name"] = _g("xhs_name")[:40]
                cfg["xhs_url"] = _g("xhs_url")[:300]
                _publish_promo(load_cfg(), d)
                _op("自媒体推广：更新小红书入口 %s" % cfg["xhs_name"])
            elif act == "publish_codes":
                _publish_invites(load_cfg(), d)
                _op("分销：手动发布推广码校验文件")
            elif act == "publish_stats":
                try:
                    _publish_promo_stats(load_cfg(), d, parse_cache())
                    _op("分销：发布推广人数统计（3v3/6v6 双模式）")
                except Exception as e:  # noqa: BLE001
                    d.setdefault("cfg", {})["stats_publish_msg"] = (
                        "发布失败：%s" % (str(e)[:160],))
            elif act == "publish_env":
                try:
                    _publish_env_status(load_cfg(), d, parse_cache())
                    _op("环境：发布环境状态给客户端预检")
                except Exception as e:  # noqa: BLE001
                    d.setdefault("cfg", {})["env_publish_msg"] = (
                        "发布失败：%s" % (str(e)[:160],))
            elif act == "adopt":
                code = _g("code").upper()
                owner = _decode_invite(code)
                if code and code not in {str(x.get("code") or "").upper()
                                        for x in items}:
                    items.append({"code": code,
                                  "name": ("UID %d 自主推广" % (owner or 0)),
                                  "contact": ("UID %d" % owner) if owner else "",
                                  "rate_new": "", "rate_active": "",
                                  "note": "客户端自助生成",
                                  "created": time.strftime("%Y-%m-%d %H:%M")})
                    _op("分销：转后台推广人 %s" % code)
            elif act == "pay":
                code = _g("code").upper()
                try:
                    amt = float(_g("amount") or 0)
                except ValueError:
                    amt = 0.0
                if code and amt > 0:
                    d.setdefault("paid", []).append({
                        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "code": code, "amount": round(amt, 2),
                        "note": _g("note")})
                    _op("分销：结算 %s %.2f 元" % (code, amt))
            if act in ("add", "edit", "del"):
                try:
                    _publish_invites(load_cfg(), d)
                except Exception:      # noqa: BLE001
                    pass
            _save_dist(d)
            self._redirect("/dist")
            return
        elif self.path == "/accounts_batch":
            uids = [str(x).strip() for x in (q.get("uid") or [])
                    if str(x).strip()]
            tag = (q.get("tag") or [""])[0].strip()
            if uids:
                notes = _load_notes()
                _now = time.strftime("%Y-%m-%d %H:%M:%S")
                for uid in uids:
                    it = notes.get(uid) or {}
                    it["tag"] = tag
                    it["updated"] = _now
                    notes[uid] = it
                _save_notes(notes)
                _op("批量账号标签：%d 个设为 %s"
                    % (len(uids), tag or "（清除）"))
            ret = (q.get("ret") or [""])[0].strip()
            if not ret.startswith("/accounts"):
                ret = "/accounts"
            self._redirect(ret)
            return
        elif self.path == "/risk_override":
            uid = (q.get("uid") or [""])[0].strip()
            act = (q.get("action") or [""])[0].strip()
            note = (q.get("note") or [""])[0].strip()[:200]
            d = _load_risk_override()
            if uid:
                if act == "allow":
                    d[uid] = {"allow_test": True, "note": note,
                              "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
                    _op("风控：允许账号 %s 测试（仅后台标记）" % uid)
                elif act == "clear":
                    d.pop(uid, None)
                    _op("风控：取消账号 %s 的允许测试" % uid)
                _save_risk_override(d)
            self._redirect("/account?uid=%s" % uid if uid else "/accounts")
            return
        elif self.path == "/env_override":
            eid = (q.get("env_id") or [""])[0].strip()
            act = (q.get("action") or [""])[0].strip()
            note = (q.get("note") or [""])[0].strip()[:200]
            ov = _load_env_override()
            if eid:
                if act == "allow":
                    ov[eid] = {"allow_test": True, "note": note,
                               "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
                    _op("环境：允许测试 %s（仅后台/预检标记）" % eid)
                elif act == "clean":
                    ov[eid] = {"mark_clean": True, "note": note,
                               "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
                    _op("环境：人工标记干净 %s" % eid)
                elif act == "clear":
                    ov.pop(eid, None)
                    _op("环境：取消人工覆盖 %s" % eid)
                _save_env_override(ov)
                try:
                    _publish_env_status(load_cfg(), _load_dist(), parse_cache())
                except Exception:      # noqa: BLE001
                    pass
            self._redirect("/environments")
            return
        elif self.path == "/cooldown_clear":
            uid = (q.get("uid") or [""])[0].strip()
            act = (q.get("action") or [""])[0].strip()
            note = (q.get("note") or [""])[0].strip()[:200]
            d = _load_cooldown_clear()
            if uid:
                if act == "clear":
                    d[uid] = {"ts": time.time(), "note": note,
                              "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
                    _op("冷却：后台解除账号 %s 本地冷却" % uid)
                elif act == "undo":
                    d.pop(uid, None)
                    _op("冷却：撤销账号 %s 的解除记录" % uid)
                _save_cooldown_clear(d)
                try:
                    _publish_cooldown_clear(load_cfg(), _load_dist(), parse_cache())
                except Exception:      # noqa: BLE001
                    pass
            self._redirect("/cooldowns")
            return
        elif self.path == "/account_note":
            uid = (q.get("uid") or [""])[0].strip()
            notes = _load_notes()
            if uid:
                it = notes.get(uid) or {}
                it.update({"tag": (q.get("tag") or [""])[0].strip(),
                           "note": (q.get("note") or [""])[0].strip(),
                           "updated": time.strftime("%Y-%m-%d %H:%M:%S")})
                notes[uid] = it
                _save_notes(notes)
                _op("账号标签/备注：%s tag=%s" % (uid, it.get("tag")))
            self._redirect("/accounts")
        elif self.path == "/feedback":
            items = _load_feedback()
            act = (q.get("action") or [""])[0]
            if act == "add":
                try:
                    _nid = max([int(x.get("id") or 0) for x in items] or [0]) + 1
                except Exception:      # noqa: BLE001
                    _nid = 1
                items.append({"id": _nid,
                              "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                              "uid": (q.get("uid") or [""])[0].strip(),
                              "version": (q.get("version") or [""])[0].strip(),
                              "category": (q.get("category") or ["其他"])[0],
                              "content": (q.get("content") or [""])[0].strip(),
                              "status": "open", "note": ""})
            elif act == "status":
                try:
                    _id = int((q.get("id") or ["0"])[0])
                except ValueError:
                    _id = 0
                for x in items:
                    if int(x.get("id") or 0) == _id:
                        x["status"] = ("fixed" if x.get("status") != "fixed"
                                       else "open")
                        x["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            elif act == "delete":
                try:
                    _id = int((q.get("id") or ["0"])[0])
                except ValueError:
                    _id = 0
                items = [x for x in items if int(x.get("id") or 0) != _id]
            _save_feedback(items)
            _op("反馈操作：%s %s" % (act, (q.get("id") or [""])[0]))
            self._redirect("/feedback")
        elif (self.path == "/release"
                and (q.get("action") or [""])[0] in ("publish", "validate")):
            ver = (q.get("version") or [""])[0]
            notes = (q.get("notes") or [""])[0]
            zp = (q.get("zip_path") or [""])[0] or None
            if (q.get("action") or [""])[0] == "validate":
                _ok, _checks = validate_update_package(ver, zp)
                global LAST_PUBLISH
                LAST_PUBLISH = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "version": ver, "ok": _ok,
                                "checks": _checks,
                                "msg": ("校验通过，可以发布" if _ok else "校验未通过")}
                self._redirect("/release")
                return
            _rel, err = publish_update(self.cfg, ver, notes, zp)
            _op("发布 v%s：%s" % (ver, err or "成功"))
            if err:
                LAST_PUBLISH.update({"ok": False, "msg": err,
                                     "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
            with LOCK:
                Handler.data = parse_cache()
            self._redirect("/release")
        elif self.path == "/config":
            cfg = dict(self.cfg)
            for k in ("endpoint", "bucket", "ak_id", "ak_secret", "port",
                      "auto_sync_min", "alert_sync_min", "alert_reject",
                      "alert_abnormal_pct", "alert_reject_pct",
                      "log_keep_days", "log_keep_count",
                      "alert_webhook", "alert_webhook_tpl", "admin_token"):
                if k in q:
                    cfg[k] = q[k][0].strip()
            save_cfg(cfg)
            Handler.cfg = cfg
            self._redirect("/config")
        elif self.path == "/del_log":
            fname = (q.get("f") or [""])[0]
            fname = os.path.basename(fname or "")
            remote = (q.get("remote") or [""])[0] == "1"
            _msg = "已删除本地"
            if remote and fname:
                try:
                    _oss = OSS(self.cfg)
                    if _oss.ready():
                        _oss.delete("logs/" + fname)
                        _msg = "已删除本地 + OSS 远端"
                    else:
                        _msg = "已删除本地（未配置 AK，远端未删）"
                except Exception as _e:        # noqa: BLE001
                    _msg = "本地已删，远端删除失败：%s" % (str(_e)[:100],)
            try:
                cfg = dict(self.cfg)
                dl = list(cfg.get("del_files") or [])
                if fname and fname not in dl:
                    dl.append(fname)
                cfg["del_files"] = dl[-500:]
                cfg["last_del_msg"] = "%s：%s" % (fname, _msg)
                save_cfg(cfg)
                Handler.cfg = cfg
                idx = _load_json(INDEX_PATH, {})
                idx.pop(fname, None)
                _save_json(INDEX_PATH, idx)
                fp = os.path.join(LOG_DIR, fname)
                if os.path.isfile(fp):
                    os.remove(fp)
                if os.path.isfile(PARSED_PATH):
                    os.remove(PARSED_PATH)
                with LOCK:
                    Handler.data = parse_cache()
                _op("删除本地日志包：%s" % fname)
            except Exception:          # noqa: BLE001
                pass
            self._redirect("/logs")
        elif self.path == "/release":
            rel = _load_json(RELEASE_PATH, DEFAULT_RELEASE)
            for k in ("version", "lanzou_url", "lanzou_pwd", "update_url",
                      "sha256", "notes"):
                if k in q:
                    rel[k] = q[k][0].strip()
            rel["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _save_json(RELEASE_PATH, rel)
            self._redirect("/release")
        else:
            self._send(b"404", code=404)


def main():
    cfg = load_cfg()
    Handler.cfg = cfg
    port = cfg.get("port") or 8765
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        _cr = cleanup_logs(cfg)
        if _cr:
            print("[admin] 清理本地日志缓存 %d 个" % _cr, flush=True)
    except Exception:              # noqa: BLE001
        pass
    Handler.data = parse_cache()
    msg = "未配置 AK，仅本地分析"
    if OSS(cfg).ready():
        _t0 = time.time()
        n, err = sync_from_oss(cfg)
        _record_sync(time.time() - _t0, n, err)
        try:
            sync_feedback(cfg)
        except Exception:              # noqa: BLE001
            pass
        with LOCK:
            Handler.data = parse_cache()
        msg = ("已同步 %d 个日志包" % n) if not err else err
    print("[admin] http://127.0.0.1:%d  %s" % (port, msg), flush=True)

    def _auto():
        while True:
            try:
                every = max(1, int(Handler.cfg.get("auto_sync_min") or 1)) * 60
            except Exception:          # noqa: BLE001
                every = 600
            time.sleep(every)
            try:
                _t0 = time.time()
                _n, _err = sync_from_oss(Handler.cfg)
                _record_sync(time.time() - _t0, _n, _err)
                try:
                    sync_feedback(Handler.cfg)
                except Exception:      # noqa: BLE001
                    pass
                if not _err:
                    with LOCK:
                        Handler.data = parse_cache()
                    try:
                        _record_alerts(_alerts(Handler.data))
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:          # noqa: BLE001
                pass

    threading.Thread(target=_auto, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
