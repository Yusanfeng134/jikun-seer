# -*- coding: utf-8 -*-
"""离线自检：验证 battle_bot 的进场加载握手会按真实抓包的帧序发送。

不联网：monkeypatch tmf_client.send_cmd，记录机器人发出的 (cmd, body)。
"""
import io
import sys

sys.path.insert(0, r"E:\seer研究室\work")
import battle_bot  # noqa: E402

sent = []


def fake_send_cmd(sess, cmd, body=b""):
    sent.append((cmd, bytes(body)))
    return 0x1234


battle_bot.C.send_cmd = fake_send_cmd


class FakeSock:
    def __init__(self):
        self.sent = []

    def sendall(self, b):
        self.sent.append(b)


class FakeSession:
    def __init__(self):
        self.sock = FakeSock()
        self.uid = 919067599
        self.key = b"0123456789"
        self.state = 0
        self.stop = None


bot = battle_bot.BattleBot(io.StringIO(), mode=1)
bot.sess = FakeSession()
bot.uid = 919067599
bot.key = b"0123456789"
bot.opp_uid = 0x1AAFF121
bot.bp_stage = 3
bot.phase = "bp_done"
bot.battle_load()

expected = [
    (9414, b""),
    (9414, b""),
    (43706, b""),
    (2051, bytes.fromhex("1aaff121")),
    (2441, bytes.fromhex("0000000a")),
    (2441, bytes.fromhex("0000003d")),
    (2441, bytes.fromhex("00000064")),
    (2404, b""),
]
print("实际发送:", [(c, b.hex()) for c, b in sent])
ok = len(sent) == len(expected) and all(
    sent[i][0] == expected[i][0] and sent[i][1] == expected[i][1]
    for i in range(len(expected)))
print("与真实抓包帧序一致:", "✅" if ok else "❌")
sys.exit(0 if ok else 1)
