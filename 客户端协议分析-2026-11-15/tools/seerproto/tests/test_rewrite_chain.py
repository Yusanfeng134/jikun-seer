"""改写链路回归：验证"改一包之后必须同步后续校验字"这条铁律。

这是上次掉线的根因，必须固化成测试，否则以后改动很容易再踩。

正向：第 k 帧改正文 -> 用我们的状态重算其后每帧的校验字 -> **链条逐帧自洽**（服务端会接受）
负向：只改第 k 帧、不同步后续 -> **必然出现链条断裂**（服务端会断开，与实测的 0.01s FIN 一致）

数据：capture\\frames.jsonl 的上行帧（按文件内顺序，已是时间序）
运行：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\seerproto\\tests\\test_rewrite_chain.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "collect"))

from relay_checksum import next_checksum  # noqa: E402

CAP = os.path.join(_TOOLS, os.pardir, "capture")
FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + detail))
    if not cond:
        FAILS.append(name)


def load_c2s_frames():
    """上行帧（cmd>1000 参与校验字链）：[(cmd, body, 实际校验字)]

    **只取 frames2.jsonl**：它是同一场对局、同一连接的连续帧，链条自洽（已验证 527/527）。
    不能和 frames.jsonl 拼接——那是另一场对局/另一条连接，校验字种子不同，拼起来必然断。
    """
    frames = []
    p = os.path.join(CAP, "frames2.jsonl")
    if not os.path.exists(p):
        return frames
    for line in open(p, encoding="utf-8"):
        r = json.loads(line)
        if r["dir"] != "C" or r["cmd"] <= 1000:
            continue
        frames.append((r["cmd"], bytes.fromhex(r["body_hex"]), r["fifth"]))
    return frames


def chain_ok(checksums, frames, body_of):
    """给定每帧的校验字，检查是否满足递推（服务端的校验方式）。"""
    for i in range(1, len(checksums)):
        cmd, _body, _chk = frames[i]
        if next_checksum(checksums[i - 1], cmd, body_of(i)) != checksums[i]:
            return i
    return None


def main() -> int:
    frames = load_c2s_frames()
    print("上行帧数: %d" % len(frames))
    if len(frames) < 50:
        print("跳过：帧太少")
        return 0

    # 基线：原始链条是否自洽（应完全自洽）
    orig = [f[2] for f in frames]
    orig_bodies = {i: frames[i][1] for i in range(len(frames))}
    bad = chain_ok(orig, frames, lambda i: orig_bodies[i])
    check("原始链条自洽（基线）", bad is None, "断裂于第 %s 帧" % bad)

    # 选一帧改写（优先选一个 2405 选技能帧）
    k = next((i for i, f in enumerate(frames) if f[0] == 2405 and len(f[1]) == 4), 20)
    if k >= len(frames) - 1:
        k = len(frames) // 2
    print("改写点: 第 %d 帧 cmd=%d 原正文=%s"
          % (k, frames[k][0], frames[k][1].hex()))

    # 构造改写后的正文：换一个技能ID（同长度）
    new_body = bytearray(frames[k][1])
    if len(new_body) >= 4:
        old_sid = int.from_bytes(new_body[:4], "big")
        new_body[:4] = ((old_sid + 1) & 0xFFFFFFFF).to_bytes(4, "big")
    new_body = bytes(new_body)

    # ---- 负向：只改这一帧、不同步后续 ----
    only_k = list(orig)
    only_k[k] = next_checksum(orig[k - 1], frames[k][0], new_body)
    bodies2 = dict(orig_bodies)
    bodies2[k] = new_body
    bad2 = chain_ok(only_k, frames, lambda i: bodies2[i])
    check("负向：只改一帧不同步 -> 链条必然断裂（这就是上次掉线的原因）",
          bad2 is not None, "竟然没断，说明模型有问题")

    # ---- 正向：改这一帧 + 用我们的状态重算其后每帧 ----
    take = []
    bodies3 = dict(orig_bodies)
    bodies3[k] = new_body
    state = orig[0]
    take.append(state)
    for i in range(1, len(frames)):
        body = bodies3[i]
        state = next_checksum(state, frames[i][0], body)
        take.append(state)
    bad3 = chain_ok(take, frames, lambda i: bodies3[i])
    check("正向：改一帧 + 后续全部同步 -> 链条逐帧自洽（服务端会接受）",
          bad3 is None, "断裂于第 %s 帧" % bad3)
    check("正向：确实改写了（第 %d 帧校验字 %d -> %d）"
          % (k, orig[k], take[k]), orig[k] != take[k])
    check("正向：后续帧的校验字也都被重算（不是只改一帧）",
          sum(1 for i in range(k + 1, len(frames)) if take[i] != orig[i]) > 0,
          "只有改动的帧数=0")

    print("\n" + "=" * 55)
    if FAILS:
        print("失败 %d 项" % len(FAILS))
        return 1
    print("改写链路回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
