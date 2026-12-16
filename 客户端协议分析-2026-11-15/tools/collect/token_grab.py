"""从 Seer.exe 内存里抓登录帧（1001）与会话地址。

原理：客户端在连游戏服前，会把要发的登录帧（525 字节：17 字节头 + 16 字节凭据 +
      ASCII "taomee" + 数据）放在内存缓冲区里。扫描进程内存找到 "taomee" 标记，
     往回 16 字节是凭据、再往回 17 字节是帧头，校验帧头即得完整帧。
      同时扫描内存里的点分 IP 字符串，找游戏服地址。

用法（需管理员）：
    python token_grab.py --log C:\\pktcap\\token_grab.log --wait 300 [--kill]
      --kill : 抓到后立刻结束 Seer.exe（抢在它使用 token 之前）
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import os
import re
import struct
import sys
import time

k32 = ctypes.windll.kernel32

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01

MARK = b"taomee"
FRAME_LEN = 525
UID_EXPECT = 919067599
IP_RE = re.compile(rb"\b(?:1?\d?\d|2[0-4]\d|25[0-5])(?:\.(?:1?\d?\d|2[0-4]\d|25[0-5])){3}\b")


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p),
                ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD),
                ("RegionSize", ctypes.c_size_t),
                ("State", wt.DWORD),
                ("Protect", wt.DWORD),
                ("Type", wt.DWORD)]


LOG_PATH = ""
DUMPS = []


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if LOG_PATH:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def find_pid(name="Seer.exe"):
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % name,
                              "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:                                    # noqa: BLE001
        return None
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == name.lower():
            try:
                return int(parts[1])
            except ValueError:
                continue
    return None


def read_mem(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    n = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(n))
    if not ok:
        return None
    return buf.raw[:n.value]


def scan_once(pid):
    """扫一遍进程内存，返回 (登录帧, 服务器地址列表)。"""
    h = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not h:
        return None, [], "OpenProcess 失败(需要管理员)"
    frame = None
    ips = set()
    addr = 0
    mbi = MBI()
    try:
        while k32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(mbi),
                                 ctypes.sizeof(mbi)):
            base = mbi.BaseAddress or 0
            size = mbi.RegionSize or 0
            # 只扫私有堆（MEM_PRIVATE=0x20000），跳过镜像/映射，速度快很多
            if (mbi.State == MEM_COMMIT and not (mbi.Protect & PAGE_GUARD)
                    and not (mbi.Protect & PAGE_NOACCESS)
                    and (mbi.Type == 0x20000)
                    and size <= 64 * 1024 * 1024):
                data = read_mem(h, base, size)
                if data:
                    if MARK in data and len(DUMPS) < 12:
                        for m2 in re.finditer(re.escape(MARK), data):
                            hit2 = m2.start()
                            ctx = data[max(0, hit2 - 40):hit2 + 40]
                            DUMPS.append((base + hit2, ctx))
                            if len(DUMPS) >= 12:
                                break
                    if frame is None and MARK in data:
                        for m in re.finditer(re.escape(MARK), data):
                            hit = m.start()
                            start = hit - 16 - 17
                            if start < 0:
                                continue
                            cand = data[start:start + FRAME_LEN]
                            if len(cand) < FRAME_LEN:
                                continue
                            total = int.from_bytes(cand[0:4], "big")
                            flag = cand[4]
                            cmd = int.from_bytes(cand[5:9], "big")
                            uid = int.from_bytes(cand[9:13], "big")
                            if (total == FRAME_LEN and flag == 0x31 and cmd == 1001
                                    and uid == UID_EXPECT):
                                frame = bytes(cand)
                                break
                    for m in IP_RE.finditer(data):
                        s = m.group(0).decode()
                        if s.startswith(("127.", "0.0.0.0", "255.")):
                            continue
                        ips.add(s)
            addr = base + size
            if addr <= base:
                break
    finally:
        k32.CloseHandle(h)
    if DUMPS:
        log("taomee 命中上下文(%d 处，hex；看 16 字节凭据在不在前面):" % len(DUMPS))
        for addr2, ctx in DUMPS[:12]:
            log("   @0x%x %s" % (addr2, ctx.hex()))
        DUMPS.clear()
    return frame, sorted(ips), None


def main(argv=None):
    global LOG_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="")
    ap.add_argument("--wait", type=int, default=300, help="最多等待多少秒")
    ap.add_argument("--kill", action="store_true", help="抓到后结束 Seer.exe")
    ap.add_argument("--out", default=r"C:\pktcap\login_1001_mem.bin")
    args = ap.parse_args(argv)
    LOG_PATH = args.log
    log("=== token_grab 开始, 等 Seer.exe ===")

    deadline = time.time() + args.wait
    pid = None
    frame = None
    ips = []
    while time.time() < deadline:
        if not pid:
            pid = find_pid()
            if pid:
                log("找到 Seer.exe pid=%d，开始扫内存" % pid)
        if pid:
            fr, ips_found, err = scan_once(pid)
            if err:
                log("扫描错误: %s" % err)
                return 2
            if fr:
                frame = fr
                ips = ips_found
                break
            if int(time.time()) % 5 == 0:
                log("扫描中… 已见 IP %d 个" % len(ips_found))
        time.sleep(0.4)

    if not frame:
        log("超时：没在内存里找到登录帧")
        return 1

    open(args.out, "wb").write(frame)
    key = frame[17:33].hex()
    log("!! 抓到登录帧 %d 字节 -> %s" % (len(frame), args.out))
    log("   凭据(16B) = %s" % key)
    log("   候选服务器 IP: %s" % (ips[:12],))

    if args.kill:
        try:
            import subprocess
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=10)
            log("已结束 Seer.exe pid=%d（抢在它使用 token 之前）" % pid)
        except Exception as e:                           # noqa: BLE001
            log("结束进程失败: %s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
