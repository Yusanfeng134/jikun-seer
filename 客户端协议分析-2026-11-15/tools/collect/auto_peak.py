"""自动巅峰（自建客户端版）：登录 → 45137 进巅峰 → BP → 战斗出招（协议层，无 UI）。

协议依据：自建客户端-协议打通记录-2026-11-17.md
  45137 join: C body=00000001 00000002
  BP: S2C 45144(空体) → C 45144 = 8×BE32 [阶段][模式][上下文][5 槽]
  开战: S2C 2404 → C 2404
  出招: S2C 47341 → C 2405(BE32 skillId) / C 2407(BE32 catchTime)
  结算: S2C 2505 / 2506

用法：
  python auto_peak.py --host 101.43.76.68 --port 1221 --token <32hex> --observe
  python auto_peak.py --host ... --port ... --token ... --seconds 600
"""

from __future__ import annotations

import argparse
import binascii
import os
import select
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from relay_checksum import RESET_CMDS, next_checksum, split_frames   # noqa: E402
from seerproto import battle, commands                              # noqa: E402

TEMPLATE = r"C:\pktcap\login_1001.bin"
LOG_PATH = r"C:\pktcap\auto_peak.log"

C_HEARTBEAT, C_TIME = 1002, 41228
C_JOIN, C_BP, C_READY, C_SKILL, C_SWITCH = 45137, 45144, 2404, 2405, 2407
S_JOIN, S_MATCH, S_BP, S_READY = 45137, 45141, 45144, 2404
S_TURN, S_START, S_BUFF, S_RESULT, S_END = 47341, 2504, 2595, 2505, 2506


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


class AutoPeak:
    def __init__(self, host, port, token_hex, observe=False):
        self.host, self.port = host, port
        self.token = bytes.fromhex(token_hex)
        self.template = open(TEMPLATE, "rb").read()
        self.uid = int.from_bytes(self.template[9:13], "big")
        self.observe = observe
        self.sock = None
        self.buf = b""
        self.state = 0
        self.logged_in = False
        self.my_pets = []          # catchTime 列表
        self.opp_pets = []
        self.active_skill = 0x8ff9  # 兜底技能（抓包里出现过的）
        self.joined = False

    # ---------------------------------------------------------------- 发送
    def send(self, cmd, body=b""):
        chk = next_checksum(self.state, cmd, body)
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + cmd.to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + body)
        self.sock.sendall(frame)
        self.state = chk
        log("  -> C %-6d len=%-4d %s" % (cmd, len(body),
                                         binascii.hexlify(body[:28]).decode()))
        return frame

    def login(self):
        log("连接 %s:%d" % (self.host, self.port))
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        body = bytearray(self.template[17:])
        body[0:16] = self.token
        chk = next_checksum(0, 1001, bytes(body))
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + (1001).to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + bytes(body))
        self.sock.sendall(frame)
        self.state = chk
        log("登录帧已发 (%d 字节)" % len(frame))

    # ---------------------------------------------------------------- 业务
    def join_peak(self):
        self.joined = True
        self.send(C_JOIN, (1).to_bytes(4, "big") + (2).to_bytes(4, "big"))

    def send_bp(self):
        slots = [p for p in self.my_pets[:5]]
        while len(slots) < 5:
            slots.append(0)
        body = (2).to_bytes(4, "big") + (2).to_bytes(4, "big") + (0).to_bytes(4, "big")
        for s in slots:
            body += int(s).to_bytes(4, "big")
        self.send(C_BP, body)

    def answer_turn(self):
        # 先用兜底技能，后续接入规则表
        self.send(C_SKILL, int(self.active_skill).to_bytes(4, "big"))

    # ---------------------------------------------------------------- 收包
    def on_frame(self, cmd, body, chk):
        if cmd in RESET_CMDS:
            self.state = chk
        if cmd == 1001 and len(body) > 16:
            self.logged_in = True
            log("!! 登录成功 S2C 1001 len=%d" % (len(body) + 17))
        elif cmd == S_JOIN:
            log("S2C 45137 进巅峰确认")
            if not self.observe and not self.joined:
                self.join_peak()
        elif cmd == S_MATCH:
            log("S2C 45141 匹配成功 %s" % binascii.hexlify(body[:16]).decode())
        elif cmd == S_BP and len(body) == 0:
            log("S2C 45144 BP 请求")
            if not self.observe:
                self.send_bp()
        elif cmd == S_READY:
            log("S2C 2404 ready")
            if not self.observe:
                self.send(C_READY)
        elif cmd == S_START:
            log("S2C 2504 战斗开始")
        elif cmd == S_TURN:
            log("S2C 47341 出招请求 len=%d" % (len(body) + 17))
            if not self.observe:
                self.answer_turn()
        elif cmd == S_END:
            log("S2C 2506 战斗结束")
        elif cmd == 43706:
            self.try_parse_pets(body)
        elif cmd == 41635:
            pass

    def try_parse_pets(self, body):
        try:
            info = battle.decode_pet_info_by_once(body)
            if isinstance(info, dict) and info.get("pets"):
                self.my_pets = [p.get("catchTime", 0) for p in info["pets"]]
                log("  我方精灵 %d 只: %s" % (len(self.my_pets), self.my_pets[:6]))
        except Exception:                                # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 主循环
    def run(self, seconds=600):
        open(LOG_PATH, "w", encoding="utf-8").close()
        self.login()
        t0 = time.time()
        next_hb = t0 + 5
        next_time = t0 + 2
        while time.time() - t0 < seconds:
            try:
                r, _w, _x = select.select([self.sock], [], [], 0.3)
            except Exception:                            # noqa: BLE001
                break
            if r:
                try:
                    chunk = self.sock.recv(262144)
                except BlockingIOError:
                    chunk = b""
                if not chunk:
                    log("服务端关闭连接")
                    break
                self.buf += chunk
                frames, tail = split_frames(self.buf)
                if frames:
                    items = [(cmd, self.buf[off + 17:off + total], chk)
                             for (off, total, _v, cmd, chk) in frames]
                    self.buf = tail
                    for cmd, body, chk in items:
                        self.on_frame(cmd, body, chk)
                    if self.logged_in and not self.joined and not self.observe:
                        time.sleep(0.3)
                        self.join_peak()
            now = time.time()
            if now >= next_hb:
                self.send(C_HEARTBEAT)
                next_hb = now + 5
            if now >= next_time:
                self.send(C_TIME, int(now).to_bytes(4, "big"))
                next_time = now + 4
        try:
            self.sock.close()
        except Exception:                                # noqa: BLE001
            pass
        log("结束")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--observe", action="store_true", default=False)
    args = ap.parse_args(argv)
    AutoPeak(args.host, args.port, args.token, observe=args.observe).run(args.seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
