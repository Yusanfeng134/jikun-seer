"""流式帧重组。

依据 SocketPacketDecoder.ReadPacket（src14\\SocketPacketDecoder.cs:49-83）：
  1. 缓冲不足 4 字节 -> 等更多数据
  2. 读 BE32 长度；不在 [17, 8388608] -> InvalidPackageLength，清空缓冲
  3. 等够 length-4 字节 -> 交出这 length-4 字节（**已去掉 4 字节长度**）
  4. 循环

因此切帧只需要"长度"这一个信息，不依赖版本字节或命令号 —— 即使某条流里版本字节异常也能切出来。
"""

from __future__ import annotations

from dataclasses import dataclass

from .codec import ByteReader
from .header import HEAD_LEN, PACKAGE_MAX, Header, decode_header


class FrameError(Exception):
    pass


@dataclass
class Frame:
    header: Header
    body: bytes
    raw: bytes          # 完整帧（含 4 字节长度）
    offset: int = 0     # 在输入流中的起始偏移

    def name(self) -> str | None:
        return self.header.name()


class FrameDecoder:
    """增量式解码器：feed(bytes) 后可反复 next_frame()。

    与客户端一致：长度非法时客户端会 Clear 缓冲；这里抛出 FrameError 并清空，
    调用方可以捕获后继续喂新数据（保留原始 argv 供排查）。
    """

    def __init__(self):
        self._buf = bytearray()
        self._consumed = 0     # 已经丢弃/产出的总字节数，用于计算 offset

    def feed(self, data: bytes) -> None:
        self._buf += data

    def buffered(self) -> int:
        return len(self._buf)

    def clear(self) -> None:
        self._consumed += len(self._buf)
        self._buf.clear()

    def next_frame(self) -> Frame | None:
        if len(self._buf) < 4:
            return None
        length = int.from_bytes(self._buf[:4], "big")
        if length < HEAD_LEN or length > PACKAGE_MAX:
            bad = int.from_bytes(self._buf[:4], "big")
            self.clear()
            raise FrameError("非法包长 %d（0x%X），已清空缓冲" % (bad, bad))
        if len(self._buf) < length:
            return None
        raw = bytes(self._buf[:length])
        offset = self._consumed
        del self._buf[:length]
        self._consumed += length
        hdr13 = raw[4:HEAD_LEN]
        header = decode_header(hdr13)
        header.length = length
        return Frame(header=header, body=raw[HEAD_LEN:], raw=raw, offset=offset)


def iter_frames(stream: bytes):
    """一次性把整段字节流切成帧（离线分析用）。"""
    dec = FrameDecoder()
    dec.feed(stream)
    while True:
        try:
            f = dec.next_frame()
        except FrameError:
            # 离线分析时遇到坏长度直接停止，把已产出的部分交回去
            return
        if f is None:
            return
        yield f
