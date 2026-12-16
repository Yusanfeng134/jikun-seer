# -*- coding: utf-8 -*-
"""
Flash 版赛尔号客户端 - 主程序

功能：
  1. 连接 Flash 游戏服
  2. 发送登录握手
  3. 进入 3v3 匹配
  4. BP（禁选/选人）
  5. 自动对战出招
  6. 结算

用法：
  python client.py --server 101.35.207.167:1273 --mode auto
"""
import argparse
import queue
import socket
import struct
import sys
import threading
import time
import traceback

from codec import (
    ANCHOR_A, ANCHOR_B, TERM, FRAME_ROLE,
    pack_frame, split_stream, parse_frame, classify,
    build_skill14, build_skill18,
)

# 服务器
SERVERS = {
    "game": [("101.35.207.167", 1273),
             ("101.35.207.167", 1249)],
    "login": [("101.43.19.60", 1863),
              ("111.229.85.11", 1863),
              ("124.220.171.66", 1863)],
}

# 会话魔数（连接后由服务器指派，这里先用观测值）
DEFAULT_SESSION = bytes.fromhex("9ebdb58c")


class FlashClient:
    def __init__(self, host, port, log=None):
        self.host = host
        self.port = port
        self.sock = None
        self.rx_buf = b""
        self.session = DEFAULT_SESSION
        self.frames = queue.Queue()
        self.raw_frames = []
        self.running = False
        self._log = log or (lambda m: None)
        self._rx_thread = None
        self.stats = {"tx": 0, "rx": 0}
        self.seq = 0x22

    # ------------------------------------------------ 连接
    def connect(self, timeout=10):
        self._log("连接 %s:%d ..." % (self.host, self.port))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(timeout)
        self.sock.connect((self.host, self.port))
        self.sock.settimeout(None)
        self.running = True
        self._rx_thread = threading.Thread(
            target=self._rx_loop, daemon=True)
        self._rx_thread.start()
        self._log("连接成功")
        return True

    def close(self):
        self.running = False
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

    # ------------------------------------------------ 收发
    def send(self, body: bytes, note=""):
        if not self.running:
            raise RuntimeError("未连接")
        data = pack_frame(body)
        self.sock.sendall(data)
        self.stats["tx"] += 1
        self._log("TX #%d %s len=%d %s"
                  % (self.stats["tx"], note, len(body), body[:24].hex()))

    def _rx_loop(self):
        while self.running:
            try:
                chunk = self.sock.recv(65536)
            except Exception as e:  # noqa: BLE001
                if self.running:
                    self._log("RX 异常: %s" % e)
                break
            if not chunk:
                self._log("服务器断开")
                break
            self.rx_buf += chunk
            frames, self.rx_buf = split_stream(self.rx_buf)
            for body in frames:
                self.stats["rx"] += 1
                self.raw_frames.append(body)
                # 首次收到时记录会话魔数
                if ANCHOR_B in body and self.session is None:
                    i = body.find(ANCHOR_B)
                    self.session = body[i:i + 4]
                    self._log("会话魔数: %s" % self.session.hex())
                info = classify(parse_frame(body))
                self.frames.put(info)
                self._log("RX #%d %s len=%d"
                          % (self.stats["rx"], info.get("kind"),
                             info.get("len", 0)))

    # ------------------------------------------------ 等待
    def wait_frames(self, n, timeout=10):
        got = []
        t0 = time.time()
        while len(got) < n and time.time() - t0 < timeout:
            try:
                got.append(self.frames.get(timeout=0.2))
            except queue.Empty:
                continue
        return got

    def drain(self, duration=1.0):
        """收集 duration 秒内的所有帧。"""
        got = []
        t0 = time.time()
        while time.time() - t0 < duration:
            try:
                got.append(self.frames.get(timeout=0.1))
            except queue.Empty:
                continue
        return got

    # ------------------------------------------------ 业务动作
    def send_heartbeat(self):
        """发送心跳（14 字节帧）。"""
        self.seq = (self.seq + 1) & 0xFF
        payload = bytes([
            0xa6, 0xc6, 0x10 | (self.seq & 0x0F),
        ])
        body = build_skill14(self.session, payload,
                             bytes.fromhex("c68755"))
        self.send(body, "heartbeat")

    def send_skill(self, skill_hex="c68755", payload_hex="a6c61e"):
        """发送技能（14 字节帧）。"""
        body = build_skill14(self.session,
                             bytes.fromhex(payload_hex),
                             bytes.fromhex(skill_hex))
        self.send(body, "skill14")

    def send_skill18(self, ftype=0x18, skill_hex="267243",
                     mid_hex="26864d", status_hex="e606"):
        """发送技能（18 字节帧）。"""
        self.seq = (self.seq + 1) & 0xFF
        body = build_skill18(self.session, self.seq, ftype,
                             bytes.fromhex(mid_hex),
                             bytes.fromhex(skill_hex),
                             bytes.fromhex(status_hex))
        self.send(body, "skill18")

    # ------------------------------------------------ 战斗循环
    def battle_loop(self, duration=180, skill_cycle=None,
                    on_round=None):
        """
        自动对战循环。

        skill_cycle: 技能序列 [('14','c68755','a6c61e'), ...]
        """
        if skill_cycle is None:
            skill_cycle = [
                ("14", "c68755", "a6c61e"),   # 普攻
                ("14", "46a259", "c68613"),   # 技能A
                ("18", "267243", "26864d"),   # 技能B
                ("14", "c68755", "a6c61e"),
            ]

        t0 = time.time()
        n = 0
        rounds = 0
        while time.time() - t0 < duration and self.running:
            kind, sk, extra = skill_cycle[n % len(skill_cycle)]
            try:
                if kind == "14":
                    self.send_skill(sk, extra)
                else:
                    self.send_skill18(0x18, sk, extra, "e606")
            except Exception as e:  # noqa: BLE001
                self._log("发送失败: %s" % e)
                break
            n += 1

            # 等响应
            fs = self.drain(0.45)
            for info in fs:
                if info.get("kind") == "round":
                    rounds += 1
                    if on_round:
                        try:
                            on_round(rounds, info)
                        except Exception:  # noqa: BLE001
                            pass
            time.sleep(0.1)

        return {"sent": n, "rounds": rounds,
                "tx": self.stats["tx"], "rx": self.stats["rx"]}


# ──────────────────────────────────────────────── 命令行

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="101.35.207.167:1273")
    ap.add_argument("--mode", default="probe",
                    choices=["probe", "heartbeat", "battle"])
    ap.add_argument("--duration", type=int, default=30)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    host, port = a.server.split(":")
    port = int(port)

    def log(m):
        if a.verbose or not m.startswith(("TX", "RX")):
            print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    c = FlashClient(host, port, log)
    try:
        c.connect()
    except Exception as e:  # noqa: BLE001
        print("连接失败: %s" % e)
        return 1

    try:
        print("\n" + "=" * 64)
        print("模式: %s  服务器: %s:%d" % (a.mode, host, port))
        print("=" * 64)

        if a.mode == "probe":
            print("探测模式：等待服务器主动发送...")
            fs = c.wait_frames(5, timeout=a.duration)
            print("收到 %d 帧" % len(fs))
            for i, info in enumerate(fs, 1):
                print("  [%d] %s len=%d" %
                      (i, info.get("kind"), info.get("len", 0)))

        elif a.mode == "heartbeat":
            print("心跳模式：每 3 秒发一次心跳")
            t0 = time.time()
            while time.time() - t0 < a.duration:
                c.send_heartbeat()
                fs = c.drain(2.8)
                print("  第 %d 次心跳, 收到 %d 帧"
                      % (c.stats["tx"], len(fs)))

        elif a.mode == "battle":
            print("战斗模式：发送技能帧 %d 秒" % a.duration)

            def on_round(n, info):
                print("  ★ 回合 %d" % n)

            r = c.battle_loop(a.duration, on_round=on_round)
            print("\n结果: %s" % r)

    finally:
        c.close()
        print("\n统计: TX=%d RX=%d"
              % (c.stats["tx"], c.stats["rx"]))
        if c.raw_frames:
            print("收到的帧长度分布:")
            from collections import Counter
            for ln, n in Counter(len(f) for f in c.raw_frames).most_common():
                print("  len=%d : %d" % (ln, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
