# -*- coding: utf-8 -*-
"""
Flash 版赛尔号客户端 - 网络层

功能：
  - TCP 连接到 Flash 游戏服
  - 帧级收发（[4字节长度][body]）
  - 会话魔数自动识别
  - 异步收发 + 事件回调
"""

import socket
import struct
import threading
import time
import queue

from protocol import (
    pack_frame, split_frames, SESSION_MAGIC, ANCHOR_SKILL,
)

# Flash 版服务器（从 seerlogin.61.com/ip.txt 获取）
FLASH_LOGIN_SERVERS = [
    ("101.43.19.60", 1863),
    ("111.229.85.11", 1863),
    ("124.220.171.66", 1863),
]
# 实测游戏服（通过登录服动态分配，这里是观测到的）
FLASH_GAME_SERVERS = [
    ("101.35.207.167", 1273),
    ("101.35.207.167", 1249),
    ("101.43.19.60", 1864),
]


class FlashConnection:
    """Flash 游戏服连接。"""

    def __init__(self, host, port, log=None):
        self.host = host
        self.port = port
        self.sock = None
        self._buf = b""
        self._running = False
        self._rx_thread = None
        self._log = log or (lambda m: None)
        self.session_magic = None      # 会话魔数（从服务器收到的第一帧提取）
        self.on_frame = None           # 回调: (body: bytes)
        self.on_raw = None             # 回调: (raw_bytes)
        self.frame_count = 0
        self._send_lock = threading.Lock()
        self._pending = queue.Queue()

    # ---------------------------------------------------------- 连接
    def connect(self, timeout=10):
        self._log("连接 %s:%d ..." % (self.host, self.port))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(timeout)
        self.sock.connect((self.host, self.port))
        self.sock.settimeout(None)
        self._running = True
        self._rx_thread = threading.Thread(
            target=self._rx_loop, name="flash-rx", daemon=True)
        self._rx_thread.start()
        self._log("连接成功")
        return True

    def close(self):
        self._running = False
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except Exception:  # noqa: BLE001
                pass
            try:
                self.sock.close()
            except Exception:  # noqa: BLE001
                pass
        self.sock = None

    @property
    def connected(self):
        return self._running and self.sock is not None

    # ---------------------------------------------------------- 发送
    def send_frame(self, body):
        if not self.connected:
            raise RuntimeError("未连接")
        data = pack_frame(body)
        with self._send_lock:
            self.sock.sendall(data)
        self._log("TX %d 字节: %s" % (len(body), body[:32].hex()))

    def send_raw(self, data):
        if not self.connected:
            raise RuntimeError("未连接")
        with self._send_lock:
            self.sock.sendall(data)

    # ---------------------------------------------------------- 接收
    def _rx_loop(self):
        while self._running:
            try:
                chunk = self.sock.recv(65536)
            except Exception as e:  # noqa: BLE001
                if self._running:
                    self._log("接收异常: %s" % e)
                break
            if not chunk:
                self._log("服务器关闭连接")
                break
            if self.on_raw:
                try:
                    self.on_raw(chunk)
                except Exception:  # noqa: BLE001
                    pass
            self._buf += chunk
            self._drain()

    def _drain(self):
        """从缓冲区切出完整帧。"""
        while len(self._buf) >= 4:
            fl = struct.unpack(">I", self._buf[:4])[0]
            if fl < 4 or fl > 65535:
                # 会话未同步时可能是原始流，尝试找锚点
                self._log("长度异常 %d，尝试重新同步" % fl)
                self._buf = self._buf[1:]
                continue
            if len(self._buf) < fl:
                return          # 帧不完整
            body = self._buf[4:fl]
            self._buf = self._buf[fl:]
            self.frame_count += 1
            self._on_body(body)

    def _on_body(self, body):
        # 首次收到会话魔数时记录
        if self.session_magic is None:
            if SESSION_MAGIC in body:
                idx = body.find(SESSION_MAGIC)
                self.session_magic = body[idx:idx + 4]
                self._log("识别会话魔数: %s" % self.session_magic.hex())
        if self.on_frame:
            try:
                self.on_frame(body)
            except Exception as e:  # noqa: BLE001
                self._log("帧回调异常: %s" % e)

    # ---------------------------------------------------------- 等待
    def wait_connected_frames(self, n, timeout=10):
        """等待收到 n 帧。"""
        t0 = time.time()
        while self.frame_count < n:
            if time.time() - t0 > timeout:
                return False
            time.sleep(0.05)
        return True

    def wait_frame(self, predicate, timeout=10):
        """等待满足条件的帧，返回该帧或 None。"""
        result = []

        def cb(body):
            if predicate(body):
                result.append(body)

        old = self.on_frame
        self.on_frame = cb
        t0 = time.time()
        try:
            while not result and time.time() - t0 < timeout:
                time.sleep(0.05)
        finally:
            self.on_frame = old
        return result[0] if result else None


def probe_servers(log=print, timeout=2):
    """探测哪些服务器可连接。"""
    alive = []
    for host, port in FLASH_GAME_SERVERS + FLASH_LOGIN_SERVERS:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            alive.append((host, port))
            log("  ✓ %s:%d 可连接" % (host, port))
        except Exception as e:  # noqa: BLE001
            log("  ✗ %s:%d %s" % (host, port, str(e)[:40]))
        finally:
            s.close()
    return alive


if __name__ == "__main__":
    print("探测 Flash 服务器...")
    probe_servers()
