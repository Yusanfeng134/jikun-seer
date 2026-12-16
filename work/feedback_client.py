# -*- coding: utf-8 -*-
"""客户端一键反馈：上传到日志桶 feedback/ 前缀，后台同步后登记 + Webhook 提醒。

文件格式（JSON）：
{
  "version": "1.3.11", "uid": 123, "ts": "2026-12-12 15:30:00",
  "category": "卡住", "content": "...", "contact": "", "mode": "6v6",
  "mid": "...", "install_id": "...", "first_run": "...",
  "sig": "HMAC-SHA256(uid|version|ts|mid|category|content)"
}
"""
import hashlib
import hmac
import json
import os
import time
import uuid

import client_paths as CP
import log_uploader as LU

_UD = (CP.WORK if os.path.basename(str(CP.WORK).rstrip("\\/")).lower() == "userdata"
       else os.path.join(CP.WORK, "userdata"))
_QUEUE_DIR = os.path.join(_UD, "feedback_queue")

CATEGORIES = ("卡住/不动", "断线/掉线", "匹配失败", "识别错误", "封号/限制", "其他")


def _sig(meta):
    try:
        secret = str(getattr(CP, "META_SIG_SECRET", "") or "")
    except Exception:                  # noqa: BLE001
        secret = ""
    if not secret:
        return ""
    fields = ("uid", "version", "ts", "mid", "category", "content")
    msg = "|".join(str(meta.get(k) or "") for k in fields)
    return hmac.new(secret.encode("utf-8"), msg.encode("utf-8"),
                    hashlib.sha256).hexdigest().upper()


def _base_url():
    try:
        u = str(LU.upload_url() or "").strip()
    except Exception:                  # noqa: BLE001
        u = ""
    return u.rstrip("/")


def _put_json(key, meta):
    import urllib.request
    url = _base_url() + "/" + key
    data = json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="PUT",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return getattr(r, "status", 200)


def build_payload(uid, category, content, contact="", mode=""):
    uid = int(uid or 0)
    content = str(content or "").strip()[:2000]
    meta = {
        "version": str(getattr(CP, "VERSION", "?")),
        "uid": uid,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "category": str(category or "其他")[:20],
        "content": content,
        "contact": str(contact or "").strip()[:60],
        "mode": str(mode or "")[:10],
        "mid": LU._machine_id(),
    }
    try:
        ii = LU._install_info()
        meta["install_id"] = ii.get("install_id") or ""
        meta["first_run"] = ii.get("first_run") or ""
    except Exception:                  # noqa: BLE001
        pass
    meta["sig"] = _sig(meta)
    return meta


def _queue_save(meta):
    try:
        os.makedirs(_QUEUE_DIR, exist_ok=True)
        name = "fb_%s_%s.json" % (meta.get("uid") or 0,
                                  uuid.uuid4().hex[:6])
        json.dump(meta, open(os.path.join(_QUEUE_DIR, name), "w",
                             encoding="utf-8"), ensure_ascii=False)
        return True
    except Exception:                  # noqa: BLE001
        return False


def submit(uid, category, content, contact="", mode=""):
    """提交反馈。返回 (ok, msg)。网络失败自动进队列，下次启动重试。"""
    if not str(content or "").strip():
        return False, "请填写反馈内容"
    meta = build_payload(uid, category, content, contact, mode)
    key = "feedback/%s_%s_%s.json" % (
        meta.get("uid") or 0, time.strftime("%Y%m%d_%H%M%S"),
        uuid.uuid4().hex[:6])
    if not _base_url():
        _queue_save(meta)
        return False, "未配置上传地址，反馈已保存本地"
    try:
        _put_json(key, meta)
        return True, "反馈已提交，感谢！"
    except Exception as e:              # noqa: BLE001
        _queue_save(meta)
        return False, "网络失败，已保存待重试（%s）" % str(e)[:40]


def flush_queue(uid=0):
    """重试队列里的反馈（启动/退出时调用）。返回成功条数。"""
    ok = 0
    try:
        if not os.path.isdir(_QUEUE_DIR):
            return 0
        for fn in sorted(os.listdir(_QUEUE_DIR)):
            if not fn.endswith(".json"):
                continue
            fp = os.path.join(_QUEUE_DIR, fn)
            try:
                meta = json.load(open(fp, encoding="utf-8"))
            except Exception:          # noqa: BLE001
                continue
            key = "feedback/%s_%s_%s.json" % (
                meta.get("uid") or uid, time.strftime("%Y%m%d_%H%M%S"),
                uuid.uuid4().hex[:6])
            try:
                _put_json(key, meta)
                os.remove(fp)
                ok += 1
            except Exception:          # noqa: BLE001
                break
    except Exception:                  # noqa: BLE001
        pass
    return ok
