# -*- coding: utf-8 -*-
"""单账号进程锁：同一个 uid 只允许一个对战国同时连接。

背景（2026-11-19 事故）：
    两套客户端同时登录同一个 uid 916411792，新连接把旧连接挤掉，
    服务端回 `S2C 1001 len=17` 后断线，两边互相踢，表现为"反应很慢"。

设计要点：
    1. 用**操作系统级文件锁**（msvcrt.locking），进程被强杀时锁自动释放，
       不会留下"假死锁文件"让下次启动永远失败。
    2. 锁文件按 uid 命名：`<PKTCAP>\\locks\\uid_<uid>.lock`。
       内容写 pid / 启动时间 / 进程名，方便人看是谁占着。
    3. 拿不到锁时，附带**残留进程诊断**：列出同 Python 运行时的进程，
       直接告诉用户"有 N 个客户端在跑"。
    4. 惰性可选依赖：任何异常都退化为"不阻塞"（fail-open），
       绝不能让加锁本身把产品卡死。

用法：
    from account_lock import AccountLock

    lock = AccountLock(uid)
    ok, msg = lock.acquire()
    if not ok:
        log(msg)          # 已有别的进程在用这个号
        return
    try:
        ...登录、对战...
    finally:
        lock.release()
"""

from __future__ import annotations

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

try:
    import paths  # noqa: E402
except Exception:                                    # noqa: BLE001
    paths = None


def _lock_dir() -> str:
    base = getattr(paths, "PKTCAP", r"C:\pktcap") if paths else r"C:\pktcap"
    d = os.path.join(base, "locks")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def lock_path(uid) -> str:
    return os.path.join(_lock_dir(), "uid_%s.lock" % str(uid))


# ---------------------------------------------------------------- 残留诊断
def sibling_processes(min_mb=20.0):
    """返回同 Python 运行时的**其它对战国**进程 [(pid, 内存MB)]。

    只保留内存 > min_mb 的进程：venv 启动器壳（3–8MB）不计入，
    避免把"一个对战国 + 它的启动器"误报成多个客户端。
    """
    out = []
    try:
        import subprocess
        me = os.getpid()
        exe = sys.executable
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq %s" % os.path.basename(exe), "/FO", "CSV"],
            capture_output=True, text=True, timeout=8,
            encoding="gbk", errors="ignore")
        import csv
        import io
        for row in csv.reader(io.StringIO(r.stdout or "")):
            if len(row) < 5 or not row[0].strip('"').lower().endswith(".exe"):
                continue
            try:
                pid = int(row[1].strip('"'))
            except (TypeError, ValueError):
                continue
            if pid == me:
                continue
            try:
                mem = float(str(row[4]).replace(",", "").replace(" K", "").strip())
                mem = mem / 1024.0                    # KB -> MB
            except (TypeError, ValueError):
                mem = 0.0
            if mem >= min_mb:
                out.append(pid)
    except Exception:                                # noqa: BLE001
        pass
    return out


def describe_holders() -> str:
    """锁被占用时给出可读诊断。"""
    procs = sibling_processes()
    if not procs:
        return "该账号已被占用，但未检测到其它对战国进程（可能刚退出，稍等 3 秒重试）"
    return ("检测到 %d 个对战国进程在运行（pid %s）。"
            "同一个号只能开一个，请先关掉多余的那个。"
            % (len(procs), ", ".join(str(p) for p in procs)))


# ---------------------------------------------------------------- 锁本体
class AccountLock:
    def __init__(self, uid, log=print):
        self.uid = str(uid or "")
        self.log = log
        self.path = lock_path(self.uid) if self.uid else ""
        self._fh = None
        self._held = False

    # -------- 底层文件锁
    def _try_lock(self):
        if not self.path:
            return True, "无 uid，跳过加锁"
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            import msvcrt
            fh.seek(0)
            # LK_NBLCK：非阻塞独占锁；拿不到抛 OSError
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except ImportError:
            # 非 Windows：用 fcntl
            try:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except Exception as e:                   # noqa: BLE001
                fh.close()
                return False, str(e)
        except OSError as e:
            fh.close()
            return False, str(e)
        self._fh = fh
        self._held = True
        try:
            fh.seek(0)
            fh.truncate()
            fh.write("%d\t%s\t%s\n" % (os.getpid(),
                                       time.strftime("%Y-%m-%d %H:%M:%S"),
                                       os.path.basename(sys.executable)))
            fh.flush()
        except Exception:                            # noqa: BLE001
            pass
        return True, ""

    def acquire(self, wait=0.0):
        """尝试加锁。wait>0 时轮询等待（秒）。返回 (ok, msg)。"""
        try:
            ok, err = self._try_lock()
        except Exception as e:                       # noqa: BLE001 fail-open
            return True, "加锁异常已忽略（fail-open）: %s" % e
        if ok:
            return True, ""
        end = time.time() + max(0.0, float(wait))
        while time.time() < end:
            time.sleep(1.0)
            try:
                ok, err = self._try_lock()
            except Exception:                        # noqa: BLE001
                return True, "加锁异常已忽略（fail-open）"
            if ok:
                return True, ""
        return False, "账号 %s 已在别的进程中运行。\n%s\n锁文件：%s" % (
            self.uid, describe_holders(), self.path)

    def release(self):
        if self._fh is None:
            return
        try:
            import msvcrt
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:                            # noqa: BLE001
            pass
        try:
            self._fh.close()
        except Exception:                            # noqa: BLE001
            pass
        self._fh = None
        self._held = False

    @property
    def held(self):
        return self._held

    def __enter__(self):
        ok, msg = self.acquire()
        if not ok:
            raise RuntimeError(msg)
        return self

    def __exit__(self, *exc):
        self.release()
        return False


# ---------------------------------------------------------------- 运行期看护
class LockKeeper:
    """在账号锁之外再加一道"对战国互斥"：

    multi_runner 里多个账号是**不同 uid**，各自加锁不冲突；
    但同一张机器上误开两个单号进程时，它们锁的是同一个 uid，天然互斥。

    这里额外提供 `check_orphans()`：启动时提示"检测到残留客户端"。
    """

    @staticmethod
    def check_orphans(log=print, exclude=(), max_ok=1):
        """启动自检：同机已有对战国时告警。不计启动器壳（内存 < 20MB）。"""
        procs = [p for p in sibling_processes() if p not in set(exclude or ())]
        if len(procs) > max_ok:
            log("[警告] 检测到 %d 个对战国进程（pid %s），"
                "同一账号多开会互相顶号！"
                % (len(procs), ", ".join(str(p) for p in procs)))
            return procs
        return []


if __name__ == "__main__":
    # 自测：同时拿两次锁应一成一败（同进程 msvcrt 锁定是进程级的，需子进程验证）
    import subprocess
    import tempfile
    print("锁目录:", _lock_dir())
    if len(sys.argv) > 1 and sys.argv[1] == "child":
        lk = AccountLock(sys.argv[2])
        ok, msg = lk.acquire()
        print("CHILD", "OK" if ok else "BLOCKED")
        if ok:
            time.sleep(6)
            lk.release()
        sys.exit(0 if ok else 3)
    uid = "916411792"
    a = AccountLock(uid)
    ok, msg = a.acquire()
    print("第一个进程:", "拿到锁" if ok else "未拿到: " + msg)
    if ok:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "child", uid],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        print("子进程结果:", (r.stdout or "").strip(), "exit=", r.returncode)
        a.release()
        print("期望：第一个拿到锁、子进程 BLOCKED(exit=3)")
