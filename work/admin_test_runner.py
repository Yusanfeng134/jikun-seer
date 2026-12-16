# -*- coding: utf-8 -*-
"""管理后台 · 批量测试派发管理器（无 GUI 顺序执行）。

安全与风控原则：
- 严格单账号顺序执行（并发固定为 1），账号间强制安全间隔（默认 20s，最低 15s）。
- 派发前自动校验 risk_guard 冷却状态：冷却中账号自动跳过，绝不静默清冷却。
- 不向 API 或前端暴露任何 token / 密码明文，仅返回 UID、凭证就绪态、冷却状态与战绩摘要。
- 支持优雅停止（stop -> logout -> quit），不留僵尸进程。
"""
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid

WORK = os.path.dirname(os.path.abspath(__file__))
JOBS_PATH = os.path.join(WORK, "admin_test_jobs.json")
JOBS_LOG_DIR = os.path.join(WORK, "admin_cache", "test_jobs")
PY_EXE = r"C:\py312\python.exe" if os.path.isfile(r"C:\py312\python.exe") else sys.executable

_END_RE = re.compile(r"🏁\s*战斗结束\s+结果=(\S+)\s+回合=(\d+)\s+reason=(\d+)")
_ERR_KEYS = ("异常自检", "异常对局自检", "风控保护", "匹配超时", "45139", "45137", "登录失败", "20011", "Refresh Token")


def _now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _client_version():
    try:
        import client_paths as _CP
        return str(getattr(_CP, "VERSION", "") or "")
    except Exception:                          # noqa: BLE001
        return ""


def discover_test_accounts(admin_data=None, notes_map=None):
    """发现本机可派发测试的账号（脱敏：不含 token/密码）。"""
    cred_uids = set()
    for fp in glob.glob(os.path.join(WORK, "cred_*_fresh.json")):
        parts = os.path.basename(fp).split("_")
        if len(parts) >= 2 and parts[1].isdigit():
            cred_uids.add(int(parts[1]))

    ldb_uids = set()
    try:
        import token_import as _TI
        if hasattr(_TI, "import_all"):
            found = _TI.import_all() or {}
            if isinstance(found, dict):
                for k in found.keys():
                    if str(k).isdigit():
                        ldb_uids.add(int(k))
    except Exception:                          # noqa: BLE001
        pass

    # 同时纳入历史日志中出现过但有 init_*.bin 的账号（便于识别状态）
    init_uids = set()
    for fp in glob.glob(os.path.join(WORK, "init_*.bin")):
        m = re.match(r"init_(\d+)\.bin$", os.path.basename(fp))
        if m:
            init_uids.add(int(m.group(1)))

    all_uids = sorted(cred_uids | ldb_uids | init_uids)
    accs_map = (admin_data or {}).get("accounts") or {}
    notes_map = notes_map or {}

    try:
        import risk_guard as _RG
    except Exception:                          # noqa: BLE001
        _RG = None

    rows = []
    for uid in all_uids:
        su = str(uid)
        has_cred = uid in cred_uids
        has_ldb = uid in ldb_uids
        has_init = uid in init_uids
        cd_left = 0
        cd_reason = ""
        if _RG is not None:
            try:
                chk = _RG.check(uid)
                if isinstance(chk, tuple) and len(chk) >= 2:
                    # risk_guard.check 返回 (blocked_or_left, reason) 或 (left_s, msg)
                    if isinstance(chk[0], (int, float)) and chk[0] > 0:
                        cd_left = int(chk[0])
                        cd_reason = str(chk[1] or "")
                elif isinstance(chk, dict) and chk.get("left_s"):
                    cd_left = int(chk.get("left_s") or 0)
                    cd_reason = str(chk.get("reason") or "")
            except Exception:                  # noqa: BLE001
                pass

        a = accs_map.get(su) or {}
        nt = notes_map.get(su) or {}
        games = int(a.get("games") or 0)
        wins = int(a.get("wins") or 0)
        wr = round(100.0 * wins / games, 1) if games else 0.0
        ready = (has_cred or has_ldb) and cd_left <= 0
        rows.append({
            "uid": su,
            "has_cred": has_cred,
            "has_ldb": has_ldb,
            "has_init": has_init,
            "ready": ready,
            "cooldown_s": cd_left,
            "cooldown_reason": cd_reason,
            "tag": str(nt.get("tag") or ""),
            "note": str(nt.get("note") or ""),
            "games": games,
            "wins": wins,
            "winrate": wr,
            "version": str(a.get("version") or "-"),
            "last": str(a.get("last") or "-"),
        })
    # 可用账号排前，按历史对局数降序
    rows.sort(key=lambda r: (not r["ready"], not r["has_cred"], -r["games"], r["uid"]))
    return rows


class TestJobManager:
    """线程安全的批量测试任务队列（严格顺序单并发）。"""

    def __init__(self, on_complete=None, jobs_path=JOBS_PATH, log_dir=JOBS_LOG_DIR):
        self._lock = threading.Lock()
        self._on_complete = on_complete
        self._jobs_path = jobs_path
        self._log_dir = log_dir
        self._jobs = []
        self._active_proc = None
        self._active_job_id = None
        self._cancel_event = threading.Event()
        self._live_logs = {}  # (job_id, uid_str) -> [lines...]
        os.makedirs(self._log_dir, exist_ok=True)
        self._load()

    def _load(self):
        if not os.path.isfile(self._jobs_path):
            self._jobs = []
            return
        try:
            with open(self._jobs_path, encoding="utf-8") as fh:
                data = json.load(fh)
            items = data.get("jobs") if isinstance(data, dict) else []
            if not isinstance(items, list):
                items = []
        except Exception:                      # noqa: BLE001
            items = []
        # 清理上次服务重启残留的 running/queued 任务
        changed = False
        for j in items:
            if j.get("status") in ("running", "queued"):
                j["status"] = "interrupted"
                j["ended_at"] = j.get("ended_at") or _now_str()
                for it in j.get("items") or []:
                    if it.get("status") in ("running", "logging", "queued"):
                        it["status"] = "interrupted"
                        it["msg"] = "后台重启中断"
                changed = True
        self._jobs = items[-50:]
        if changed:
            self._save_locked()

    def _save_locked(self):
        try:
            tmp = self._jobs_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"updated": _now_str(), "jobs": self._jobs[-50:]},
                          fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self._jobs_path)
        except OSError:
            pass

    def _find_locked(self, job_id):
        for j in self._jobs:
            if j.get("id") == job_id:
                return j
        return None

    def snapshot(self, admin_data=None, notes_map=None):
        """返回供 /api/admin/test_jobs 使用的完整脱敏快照。"""
        accounts = discover_test_accounts(admin_data, notes_map)
        with self._lock:
            jobs_copy = []
            active = None
            for j in reversed(self._jobs):
                jc = json.loads(json.dumps(j, ensure_ascii=False))
                # 附带最新几行实时日志摘要（当前活跃或最近任务）
                if jc.get("id") == self._active_job_id or jc.get("status") == "running":
                    for it in jc.get("items") or []:
                        tail = self._live_logs.get((jc["id"], str(it.get("uid")))) or []
                        it["log_tail"] = tail[-25:]
                    active = jc
                jobs_copy.append(jc)
            return {
                "client_version": _client_version(),
                "running": active is not None,
                "active_job": active,
                "jobs": jobs_copy[:30],
                "accounts": accounts,
            }

    def get_log(self, job_id, uid, tail=200):
        tail = max(10, min(1000, int(tail or 200)))
        uid_s = str(uid or "").strip()
        with self._lock:
            mem = list(self._live_logs.get((job_id, uid_s)) or [])
        if mem:
            return {"job_id": job_id, "uid": uid_s, "lines": mem[-tail:], "source": "live"}
        fp = os.path.join(self._log_dir, f"{job_id}_{uid_s}.log")
        if os.path.isfile(fp):
            try:
                lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
                return {"job_id": job_id, "uid": uid_s, "lines": lines[-tail:], "source": "file"}
            except OSError:
                pass
        return {"job_id": job_id, "uid": uid_s, "lines": [], "source": "missing"}

    def start_job(self, uids, mode=2, field=None, rounds=2, gap_s=20, note=""):
        clean_uids = []
        seen = set()
        for u in (uids or []):
            s = str(u).strip()
            if s.isdigit() and s not in seen:
                seen.add(s)
                clean_uids.append(s)
        if not clean_uids:
            return False, "请至少选择一个有效账号", None
        mode = 1 if int(mode or 2) == 1 else 2
        if field is None or str(field).strip() == "":
            field = 11 if mode == 2 else 1
        else:
            field = int(field)
        rounds = max(1, min(6, int(rounds or 2)))
        gap_s = max(15, min(120, int(gap_s or 20)))
        note = str(note or "").strip()[:120]

        with self._lock:
            if self._active_job_id is not None:
                cur = self._find_locked(self._active_job_id)
                if cur and cur.get("status") in ("running", "queued"):
                    return False, f"当前已有测试任务 {self._active_job_id} 正在执行，请等待完成或先停止", cur
            jid = time.strftime("%m%d%H%M%S") + "-" + uuid.uuid4().hex[:4]
            job = {
                "id": jid,
                "created_at": _now_str(),
                "started_at": _now_str(),
                "ended_at": "",
                "version": _client_version(),
                "mode": mode,
                "mode_label": "6v6 竞技" if mode == 2 else "3v3 排位",
                "field": field,
                "rounds": rounds,
                "gap_s": gap_s,
                "note": note,
                "status": "running",
                "current_uid": "",
                "items": [{
                    "uid": u,
                    "status": "queued",
                    "msg": "排队等待",
                    "started_at": "",
                    "ended_at": "",
                    "elapsed_s": 0.0,
                    "games": 0,
                    "wins": 0,
                    "losses": 0,
                    "reason0": 0,
                    "anomalies": 0,
                    "bp_last": "",
                    "log_file": f"{jid}_{u}.log",
                } for u in clean_uids],
                "summary": {"total": len(clean_uids), "done": 0, "games": 0,
                            "wins": 0, "losses": 0, "reason0": 0, "anomalies": 0},
            }
            self._jobs.append(job)
            self._jobs = self._jobs[-50:]
            self._active_job_id = jid
            self._cancel_event.clear()
            self._save_locked()

        th = threading.Thread(target=self._run_job, args=(jid,), daemon=True)
        th.start()
        return True, f"已派发批量测试任务 {jid}（{len(clean_uids)} 个账号，每号 {rounds} 局 {job['mode_label']}）", job

    def stop_job(self, job_id=None):
        with self._lock:
            jid = job_id or self._active_job_id
            if not jid or jid != self._active_job_id:
                return False, "当前没有运行中的匹配任务"
            self._cancel_event.set()
            proc = self._active_proc
            job = self._find_locked(jid)
            if job:
                job["status"] = "stopping"
                self._save_locked()
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(json.dumps({"cmd": "stop"}) + "\n")
                proc.stdin.flush()
            except Exception:                  # noqa: BLE001
                pass
        return True, f"已向任务 {jid} 发送安全停止信号（打完/退出当前账号后结束）"

    def delete_job(self, job_id):
        with self._lock:
            if job_id == self._active_job_id:
                return False, "无法删除正在运行中的任务，请先停止"
            before = len(self._jobs)
            self._jobs = [j for j in self._jobs if j.get("id") != job_id]
            if len(self._jobs) == before:
                return False, "任务不存在"
            self._save_locked()
        return True, f"已删除测试任务记录 {job_id}"

    def _append_log(self, job_id, uid_s, line):
        with self._lock:
            buf = self._live_logs.setdefault((job_id, uid_s), [])
            buf.append(line)
            if len(buf) > 400:
                del buf[:len(buf) - 400]

    def _recompute_summary_locked(self, job):
        items = job.get("items") or []
        job["summary"] = {
            "total": len(items),
            "done": sum(1 for x in items if x.get("status") in ("done", "error", "skipped_cooldown", "stopped", "cancelled")),
            "games": sum(int(x.get("games") or 0) for x in items),
            "wins": sum(int(x.get("wins") or 0) for x in items),
            "losses": sum(int(x.get("losses") or 0) for x in items),
            "reason0": sum(int(x.get("reason0") or 0) for x in items),
            "anomalies": sum(int(x.get("anomalies") or 0) for x in items),
        }

    def _run_job(self, job_id):
        try:
            with self._lock:
                job = self._find_locked(job_id)
                if not job:
                    return
                mode = int(job["mode"])
                field = int(job["field"])
                rounds = int(job["rounds"])
                gap_s = int(job["gap_s"])
                item_uids = [it["uid"] for it in job["items"]]

            ran_any = False
            for idx, uid_s in enumerate(item_uids):
                if self._cancel_event.is_set():
                    with self._lock:
                        job = self._find_locked(job_id)
                        if job:
                            for it in job["items"][idx:]:
                                if it["status"] == "queued":
                                    it["status"] = "cancelled"
                                    it["msg"] = "任务已手动取消"
                            self._recompute_summary_locked(job)
                            self._save_locked()
                    break

                if ran_any and gap_s > 0:
                    with self._lock:
                        job = self._find_locked(job_id)
                        if job:
                            job["items"][idx]["msg"] = f"账号间安全间隔 {gap_s}s…"
                            self._save_locked()
                    for _ in range(gap_s):
                        if self._cancel_event.is_set():
                            break
                        time.sleep(1.0)
                    if self._cancel_event.is_set():
                        continue

                self._run_single_account(job_id, idx, int(uid_s), mode, field, rounds)
                ran_any = True

            with self._lock:
                job = self._find_locked(job_id)
                if job:
                    job["current_uid"] = ""
                    job["ended_at"] = _now_str()
                    job["status"] = "stopped" if self._cancel_event.is_set() else "done"
                    self._recompute_summary_locked(job)
                    self._save_locked()
        finally:
            with self._lock:
                self._active_proc = None
                if self._active_job_id == job_id:
                    self._active_job_id = None
            if callable(self._on_complete):
                try:
                    self._on_complete()
                except Exception:              # noqa: BLE001
                    pass

    def _run_single_account(self, job_id, idx, uid, mode, field, rounds):
        uid_s = str(uid)
        t0 = time.time()
        # 冷却预检：尊重 risk_guard，绝不绕过
        try:
            import risk_guard as _RG
            chk = _RG.check(uid)
            if isinstance(chk, tuple) and isinstance(chk[0], (int, float)) and chk[0] > 0:
                with self._lock:
                    job = self._find_locked(job_id)
                    if job:
                        it = job["items"][idx]
                        it["status"] = "skipped_cooldown"
                        it["msg"] = f"冷却中（剩 {int(chk[0])}s）：{chk[1]}"
                        it["ended_at"] = _now_str()
                        self._recompute_summary_locked(job)
                        self._save_locked()
                return
        except Exception:                      # noqa: BLE001
            pass

        with self._lock:
            job = self._find_locked(job_id)
            if not job:
                return
            job["current_uid"] = uid_s
            it = job["items"][idx]
            it["status"] = "logging"
            it["started_at"] = _now_str()
            it["msg"] = "正在登录无 GUI 守护进程…"
            self._save_locked()

        log_fp = os.path.join(self._log_dir, f"{job_id}_{uid_s}.log")
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["FLASH_SPEED_DEBUG"] = "1"
        env["FLASH_BATTLE_DEBUG"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [PY_EXE, "-X", "utf8", os.path.join(WORK, "client_main.py"), "--mode", "daemon"],
            cwd=WORK, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", bufsize=1, creationflags=flags,
        )
        with self._lock:
            self._active_proc = proc

        state = {"cur": "boot", "logged_in": False, "saw_running": False, "done": False, "err": ""}
        st_lock = threading.Lock()

        def _send(obj):
            try:
                proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except Exception:                  # noqa: BLE001
                pass

        def _reader():
            try:
                with open(log_fp, "w", encoding="utf-8") as lf:
                    for raw in proc.stdout:
                        line = raw.rstrip("\r\n")
                        lf.write(line + "\n")
                        lf.flush()
                        if line.startswith("@@EVT@@"):
                            try:
                                ev = json.loads(line[7:])
                            except Exception:  # noqa: BLE001
                                continue
                            et = ev.get("type")
                            if et == "log":
                                txt = str(ev.get("line") or "")
                                self._append_log(job_id, uid_s, txt)
                                m_end = _END_RE.search(txt)
                                with self._lock:
                                    j = self._find_locked(job_id)
                                    if j:
                                        item = j["items"][idx]
                                        if m_end:
                                            res_s, rnd_s, rsn_s = m_end.group(1), int(m_end.group(2)), int(m_end.group(3))
                                            item["games"] += 1
                                            if res_s == "胜":
                                                item["wins"] += 1
                                            elif res_s == "负":
                                                item["losses"] += 1
                                            if rsn_s == 0:
                                                item["reason0"] += 1
                                            item["msg"] = f"已完赛 {item['games']}/{rounds}（最近 {res_s} {rnd_s}回合 r={rsn_s}）"
                                            self._recompute_summary_locked(j)
                                            self._save_locked()
                                        elif "BP: 禁" in txt:
                                            item["bp_last"] = txt.split("BP:", 1)[-1].strip()[:120]
                                        elif any(k in txt for k in _ERR_KEYS) and "回执含对手" not in txt:
                                            item["anomalies"] += 1
                                            self._recompute_summary_locked(j)
                            elif et == "status":
                                st = str(ev.get("state") or "")
                                msg = str(ev.get("msg") or "")
                                self._append_log(job_id, uid_s, f"[STATUS] {st}: {msg}")
                                with st_lock:
                                    state["cur"] = st
                                    if st == "online" and not state["logged_in"]:
                                        state["logged_in"] = True
                                    elif st == "running":
                                        state["saw_running"] = True
                                    elif st in ("online", "offline") and state["saw_running"]:
                                        state["done"] = True
                                    elif st == "error":
                                        state["err"] = msg
                                        state["done"] = True
                                with self._lock:
                                    j = self._find_locked(job_id)
                                    if j:
                                        item = j["items"][idx]
                                        if st == "running":
                                            item["status"] = "running"
                                        if msg:
                                            item["msg"] = msg[:100]
                                        self._save_locked()
                        else:
                            self._append_log(job_id, uid_s, line)
            except Exception:                  # noqa: BLE001
                pass

        th = threading.Thread(target=_reader, daemon=True)
        th.start()

        # 等待 daemon 就绪
        t_boot = time.time()
        while time.time() - t_boot < 20 and proc.poll() is None:
            with st_lock:
                if state["cur"] != "boot":
                    break
            time.sleep(0.2)

        _send({"cmd": "login", "uid": uid, "mode": mode, "field": field})
        t_login = time.time()
        while time.time() - t_login < 60 and proc.poll() is None and not self._cancel_event.is_set():
            with st_lock:
                if state["logged_in"] or state["done"]:
                    break
            time.sleep(0.3)

        with st_lock:
            logged_in = state["logged_in"]
            err_msg = state["err"]

        if not logged_in or self._cancel_event.is_set():
            _send({"cmd": "quit"})
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            with self._lock:
                j = self._find_locked(job_id)
                if j:
                    item = j["items"][idx]
                    item["status"] = "stopped" if self._cancel_event.is_set() else "error"
                    item["msg"] = "已取消" if self._cancel_event.is_set() else (err_msg or "登录失败或超时")
                    item["ended_at"] = _now_str()
                    item["elapsed_s"] = round(time.time() - t0, 1)
                    self._recompute_summary_locked(j)
                    self._save_locked()
            return

        time.sleep(1.2)
        _send({"cmd": "start", "mode": mode, "field": field, "rounds": rounds})
        # 单号最大时长：6v6 每局 540s + 局间 95s，3v3 每局 300s + 局间 25s
        max_wait = rounds * (540 if mode == 2 else 300) + max(0, rounds - 1) * (95 if mode == 2 else 25) + 120
        t_run = time.time()
        while time.time() - t_run < max_wait and proc.poll() is None:
            with st_lock:
                if state["done"]:
                    break
            if self._cancel_event.is_set():
                _send({"cmd": "stop"})
                # 最多等 25s 优雅退出
                t_st = time.time()
                while time.time() - t_st < 25 and proc.poll() is None:
                    with st_lock:
                        if state["done"]:
                            break
                    time.sleep(0.4)
                break
            time.sleep(0.5)

        if proc.poll() is None:
            _send({"cmd": "stop"})
            time.sleep(1.0)
            _send({"cmd": "logout"})
            time.sleep(1.5)
            _send({"cmd": "quit"})
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
        th.join(timeout=3)

        with st_lock:
            err_msg = state["err"]
        with self._lock:
            j = self._find_locked(job_id)
            if j:
                item = j["items"][idx]
                item["ended_at"] = _now_str()
                item["elapsed_s"] = round(time.time() - t0, 1)
                if self._cancel_event.is_set():
                    item["status"] = "stopped"
                    item["msg"] = f"已停止（完成 {item['games']}/{rounds} 局）"
                elif err_msg:
                    item["status"] = "error"
                    item["msg"] = err_msg[:100]
                else:
                    item["status"] = "done"
                    item["msg"] = f"完成 {item['games']}/{rounds} 局（{item['wins']}胜{item['losses']}负，r0={item['reason0']}）"
                self._recompute_summary_locked(j)
                self._save_locked()
