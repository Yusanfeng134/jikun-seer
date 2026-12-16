# -*- coding: utf-8 -*-
"""重聚 6v6 全程抓包（需管理员权限运行）

流程：
  1. 关闭已在运行的重聚（会中断当前对局）
  2. frida spawn 重聚并注入 ws2_32 Hook（send/recv/WSASend/WSARecv）
  3. 重聚启动后自动/手动登录 → 抓取登录+6v6 全过程原始帧
  4. 原始帧写入 E:\seer研究室\work\frida_cj_out\cj_raw_<时间>.log
     行格式: <dir> <len> <hex>     （dir = SEND/WSASEND/RECV/WSARECV）

用法（管理员）：
  C:\py312\python.exe -X utf8 E:\seer研究室\work\capture_cj_admin.py [抓包秒数，默认 480]
"""
import io
import os
import subprocess
import sys
import time

try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace", line_buffering=True)
except Exception:
    pass

OUT = r"E:\seer研究室\work\frida_cj_out"
EXE = r"E:\seer研究室\重聚脱机巅峰【2.9.1】.exe"
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 480
os.makedirs(OUT, exist_ok=True)
START_MARK = os.path.join(OUT, "last_start.txt")
try:
    open(START_MARK, "w", encoding="utf-8").write("start %s argv=%r\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), sys.argv))
except Exception:
    pass
TS = time.strftime("%Y%m%d_%H%M%S")
RAW = os.path.join(OUT, "cj_raw_%s.log" % TS)
LOG = os.path.join(OUT, "cj_capture_%s.log" % TS)
rawf = open(RAW, "w", encoding="utf-8")
logf = open(LOG, "w", encoding="utf-8")


def log(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    logf.write(line + "\n")
    logf.flush()


JS = r"""
'use strict';
const PTR = Process.pointerSize;   // 4 = x86, 8 = x64
function hex(p, len) {
    try {
        if (!p || p.isNull() || len <= 0) return null;
        const n = Math.min(len, 1048576);
        const a = new Uint8Array(p.readByteArray(n));
        let s = '';
        for (let i = 0; i < a.length; i++) {
            const h = a[i].toString(16);
            s += (h.length < 2 ? '0' + h : h);
        }
        return s;
    } catch (e) { return null; }
}
function emit(dir, p, len) {
    const h = hex(p, len);
    if (h) send(dir + ' ' + len + ' ' + h);
}
try {
    const ws2 = Process.getModuleByName('ws2_32.dll');
    Interceptor.attach(ws2.getExportByName('send'), {
        onEnter(args) { emit('SEND', args[1], args[2].toInt32()); }
    });
    Interceptor.attach(ws2.getExportByName('recv'), {
        onEnter(args) { this.buf = args[1]; },
        onLeave(ret) {
            const n = ret.toInt32();
            if (n > 0) emit('RECV', this.buf, n);
        }
    });
    Interceptor.attach(ws2.getExportByName('WSASend'), {
        onEnter(args) {
            try {
                const bufs = ptr(args[1]);
                const cnt = args[2].toInt32();
                for (let i = 0; i < Math.min(cnt, 8); i++) {
                    const e = bufs.add(i * (PTR + 4));
                    const len = e.readU32();
                    const p = e.add(PTR).readPointer();
                    if (len > 0) emit('WSASEND', p, len);
                }
            } catch (e) {}
        }
    });
    Interceptor.attach(ws2.getExportByName('WSARecv'), {
        onEnter(args) {
            this.bufs = ptr(args[1]);
            this.cnt = args[2].toInt32();
            this.gotPtr = ptr(args[3]);
        },
        onLeave(ret) {
            try {
                const got = this.gotPtr.readU32();
                if (!got) return;
                const e = this.bufs;
                const len = e.readU32();
                const p = e.add(PTR).readPointer();
                emit('WSARECV', p, Math.min(got, len));
            } catch (e) {}
        }
    });
    send('HOOK_OK');
} catch (e) {
    send('HOOK_ERR ' + e.message);
}
"""


def ctypes_admin():
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def find_pid_by_name():
    try:
        for p in frida.get_local_device().enumerate_processes():
            if "重聚" in (p.name or ""):
                return p.pid
    except Exception:
        pass
    return None


def main():
    global frida
    import frida as _frida
    frida = _frida
    log("python=%s" % sys.executable)
    log("frida=%s" % getattr(frida, "__version__", "?"))
    log("admin=%r" % bool(ctypes_admin()))
    log("=" * 70)
    log("重聚 6v6 全程抓包  duration=%ds" % DURATION)
    log("=" * 70)
    if not os.path.exists(EXE):
        log("[失败] EXE 不存在: %s" % EXE)
        return 1
    # 1) 关闭旧进程
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-Process | Where-Object { $_.ProcessName -like '*重聚*' } | Stop-Process -Force -ErrorAction SilentlyContinue"],
                       capture_output=True, text=True, timeout=20)
        log("已关闭旧的重聚进程")
    except Exception as e:
        log("关闭旧进程失败(忽略): %s" % e)
    time.sleep(1.0)

    # 2) spawn + attach
    device = frida.get_local_device()
    pid = None
    try:
        pid = device.spawn([EXE], cwd=r"E:\seer研究室")
        log("✅ spawn 成功 PID=%d（挂起）" % pid)
    except Exception as e:
        log("❌ spawn 失败: %s" % e)
        log("→ 尝试手动方式：请现在打开重聚，脚本会等待并 attach")
        pid = None

    session = None
    if pid is not None:
        for _ in range(10):
            try:
                session = device.attach(pid)
                break
            except Exception:
                time.sleep(0.3)
    else:
        # 等待用户手动启动
        for _ in range(120):
            pid = find_pid_by_name()
            if pid:
                break
            time.sleep(0.5)
        if pid:
            log("发现重聚 PID=%d" % pid)
            for _ in range(10):
                try:
                    session = device.attach(pid)
                    break
                except Exception:
                    time.sleep(0.3)
    if not session:
        log("❌ 无法附加到重聚进程")
        return 2
    log("✅ attach 成功")

    script = session.create_script(JS)
    stats = {"frames": 0, "bytes": 0}

    def on_message(msg, data):
        if msg.get("type") == "send":
            payload = msg.get("payload") or ""
            if payload == "HOOK_OK":
                log("✅ Hook 就绪（send/recv/WSASend/WSARecv）")
                return
            if payload.startswith("HOOK_ERR"):
                log("❌ Hook 错误: %s" % payload)
                return
            parts = payload.split(" ", 2)
            if len(parts) == 3 and parts[0] in ("SEND", "RECV", "WSASEND", "WSARECV"):
                dirn, ln, hx = parts[0], parts[1], parts[2]
                if len(hx) > 0 and len(hx) % 2 == 0:
                    rawf.write("%s %s %s\n" % (dirn, ln, hx))
                    rawf.flush()
                    stats["frames"] += 1
                    stats["bytes"] += int(ln)
            elif payload.startswith("[") or payload:
                pass
        elif msg.get("type") == "error":
            log("[JS-ERR] %s" % msg.get("description"))

    script.on("message", on_message)
    try:
        script.load()
    except Exception as e:
        log("❌ 脚本加载失败: %s" % e)
        return 3
    if pid is not None:
        try:
            device.resume(pid)
            log("✅ 已恢复重聚运行")
        except Exception as e:
            log("resume 失败: %s" % e)
    log("")
    log("👉 现在请在重聚里登录并开一局 6v6（或让它自动运行），抓包 %d 秒…" % DURATION)
    t0 = time.time()
    while time.time() - t0 < DURATION:
        time.sleep(10)
        log("  [%ds] 帧=%d 字节=%d" % (int(time.time() - t0), stats["frames"], stats["bytes"]))
    log("抓包结束：帧=%d 字节=%d" % (stats["frames"], stats["bytes"]))
    log("原始帧文件: %s" % RAW)
    try:
        script.unload()
        session.detach()
    except Exception:
        pass
    rawf.close()
    logf.close()
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print(tb, flush=True)
        try:
            logf.write(tb + "\n"); logf.flush()
        except Exception:
            pass
        rc = 9
    try:
        input("按回车退出...")
    except Exception:
        pass
    raise SystemExit(rc)
