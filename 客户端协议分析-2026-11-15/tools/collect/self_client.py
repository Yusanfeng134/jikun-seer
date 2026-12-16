"""自建客户端（常驻）：模板登录 + 心跳 + 收包 + 战斗/BP 检测。

已验证：
  - 首帧 state=0 -> chk = next_checksum(0, 1001, body)，与官方抓包一致
  - 1001 body 前 16 字节替换为 token 二进制即可登录成功（模板取自官方抓包）
  - 收到 S2C 1001 后进入游戏世界（S2C 2001 ENTER_MAP）

用法：
  python self_client.py --host 111.229.168.25 --port 1212 --token 12f4b2ab... --seconds 120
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
from seerproto import battle_fsm, commands                          # noqa: E402

TEMPLATE = r"C:\pktcap\login_1001.bin"
SEQ_FILE = r"C:\pktcap\login_seq.json"
C_HEARTBEAT = 1002
C_TIME = 41228
BATTLE_CMDS = (2503, 2504, 45144, 47341, 2505, 2506, 2595, 2404)
BP_CMDS = (45139, 45144)


def log(*a):
    print(*a, flush=True)


class Client:
    def __init__(self, host, port, token_hex, template=TEMPLATE, dump=None):
        self.host, self.port = host, port
        self.token = bytes.fromhex(token_hex)
        self.template = open(template, "rb").read()
        self.uid = int.from_bytes(self.template[9:13], "big")
        self.dump = dump
        self.state = 0
        self.sock = None
        self.buf = b""
        self.nframes = 0
        self.logged_in = False
        if dump:
            open(dump, "w", encoding="utf-8").close()

    # ------------------------------------------------------------ 发送
    def send(self, cmd, body=b""):
        chk = next_checksum(self.state, cmd, body)
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + cmd.to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + body)
        self.sock.sendall(frame)
        self.state = chk
        self._record("C", cmd, body)
        return frame

    def _record(self, d, cmd, body):
        if not self.dump:
            return
        with open(self.dump, "a", encoding="utf-8") as fh:
            fh.write("%s\t%d\t%s\n" % (d, cmd, binascii.hexlify(body).decode()))

    # ------------------------------------------------------------ 登录
    def login(self):
        log("连接 %s:%d ..." % (self.host, self.port))
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        body = bytearray(self.template[17:])
        body[0:16] = self.token
        chk = next_checksum(0, 1001, bytes(body))
        frame = ((17 + len(body)).to_bytes(4, "big") + bytes([0x31])
                 + (1001).to_bytes(4, "big") + self.uid.to_bytes(4, "big")
                 + chk.to_bytes(4, "big") + bytes(body))
        self.sock.sendall(frame)
        self.state = chk
        self._record("C", 1001, bytes(body))
        log("登录帧已发送 (%d 字节)" % len(frame))

    def followup(self):
        """补发官方客户端登录后的前几帧（41345/1002/41006/1105…）。"""
        if getattr(self, "_followed", False):
            return
        self._followed = True
        try:
            import json
            seq = json.load(open(SEQ_FILE, encoding="utf-8"))["frames"]
        except Exception as e:                           # noqa: BLE001
            log("  后续帧模板不可用: %s" % e)
            return
        for fr in seq[1:9]:
            cmd = fr["cmd"]
            body = bytes.fromhex(fr["frame"])[17:]
            try:
                self.send(cmd, body)
                log("  -> 补发 cmd=%d len=%d" % (cmd, len(body)))
            except Exception as e:                       # noqa: BLE001
                log("  补发失败 cmd=%d: %s" % (cmd, e))
                return
            time.sleep(0.02)

    # ------------------------------------------------------------ 主循环
    def run(self, seconds=60):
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
                frames, self.buf = split_frames(self.buf)
                for (off, total, _ver, cmd, chk) in frames:
                    body = None
                    self.nframes += 1
                    if cmd in RESET_CMDS:
                        self.state = chk
                    if cmd == 1001 and total <= 17 and getattr(self, "followup_on", False):
                        self.followup()
                    if cmd == 1001 and total > 17 and not self.logged_in:
                        self.logged_in = True
                        log("!! 登录成功 S2C 1001 len=%d body[:16]=%s"
                            % (total, binascii.hexlify(self.last_body[:16]).decode()
                               if self.last_body else "?"))
                    elif cmd in BATTLE_CMDS:
                        log("  * cmd=%-6d %-22s len=%d" % (cmd, commands.name_of(cmd) or "?", total))
                    if cmd in BP_CMDS:
                        log("  ** BP 相关: cmd=%d len=%d" % (cmd, total))
                # 记录本轮收到的 body（用于日志）
                if frames:
                    last = frames[-1]
                    self.last_body = self.buf[-0:] or None
            now = time.time()
            if now >= next_hb:
                self.send(C_HEARTBEAT)
                next_hb = now + 5
            if now >= next_time:
                self.send(C_TIME, int(now).to_bytes(4, "big"))
                next_time = now + 4
        log("结束：共收到 %d 帧，登录%s" % (self.nframes, "成功" if self.logged_in else "未完成"))
        try:
            self.sock.close()
        except Exception:                                # noqa: BLE001
            pass

    last_body = None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--dump", default="")
    ap.add_argument("--followup", action="store_true", default=False)
    args = ap.parse_args(argv)
    c = Client(args.host, args.port, args.token, dump=args.dump or None)
    c.followup_on = bool(args.followup)
    c.run(args.seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
