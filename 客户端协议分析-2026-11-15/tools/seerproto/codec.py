"""与客户端 ByteArray 语义一致的读写器（大端）。

对应反编译：
  ByteArray.ReadUnsignedInt   -> 4 字节大端（src14\\ByteArray.cs:359-368 经 ByteConverter）
  ByteArray.ReadUnsignedShort -> 2 字节大端（ByteArray.cs:337-346，硬编码大端）
  ByteArray.ReadUTFBytes(n)   -> n 字节 UTF-8，不剥零
  ByteArray.ReadUTFByte(n)    -> n 字节 UTF-8，到第一个 \\0 截断
  ByteArray.ReadSignedInt     -> 4 字节大端有符号

写入侧注意：SerializeUtils.SerializeBinary 把 short/ushort/byte 也写成 **4 字节**，
所以写用 write_i32 而不是 write_u16（见报告 §2.2）。
"""

from __future__ import annotations

import struct


class ByteReader:
    def __init__(self, data: bytes, pos: int = 0):
        self.data = bytes(data)
        self.pos = pos

    # ---- 基础 ----
    def remaining(self) -> int:
        return len(self.data) - self.pos

    def eof(self) -> bool:
        return self.pos >= len(self.data)

    def read(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise ValueError(
                "读越界：需要 %d 字节，剩余 %d" % (n, len(self.data) - self.pos)
            )
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def skip(self, n: int) -> None:
        self.read(n)

    # ---- 数值（全部大端） ----
    def read_u8(self) -> int:
        return self.read(1)[0]

    def read_u16(self) -> int:
        return struct.unpack(">H", self.read(2))[0]

    def read_i16(self) -> int:
        return struct.unpack(">h", self.read(2))[0]

    def read_u32(self) -> int:
        return struct.unpack(">I", self.read(4))[0]

    def read_i32(self) -> int:
        return struct.unpack(">i", self.read(4))[0]

    def read_u64(self) -> int:
        return struct.unpack(">Q", self.read(8))[0]

    # ---- 字符串 ----
    def read_utf_bytes(self, n: int) -> str:
        """固定 n 字节 UTF-8，保留尾部 \\0（对应 ReadUTFBytes）。"""
        return self.read(n).decode("utf-8", "replace")

    def read_utf_byte(self, n: int) -> str:
        """固定 n 字节 UTF-8，遇到第一个 \\0 截断（对应 ReadUTFByte）。"""
        raw = self.read(n)
        i = raw.find(b"\x00")
        if i >= 0:
            raw = raw[:i]
        return raw.decode("utf-8", "replace")

    # ---- 常用组合 ----
    def read_count_and(self, fn):
        """先读 BE32 数量，再逐条解码。客户端结构体里最常见的变长数组写法。"""
        n = self.read_u32()
        return [fn(self) for _ in range(n)]


class ByteWriter:
    """只实现客户端实际会用到的写法（全部大端）。"""

    def __init__(self):
        self.buf = bytearray()

    def write_bytes(self, b: bytes) -> "ByteWriter":
        self.buf += b
        return self

    def write_u8(self, v: int) -> "ByteWriter":
        self.buf += struct.pack(">B", v & 0xFF)
        return self

    def write_u16(self, v: int) -> "ByteWriter":
        self.buf += struct.pack(">H", v & 0xFFFF)
        return self

    def write_i16(self, v: int) -> "ByteWriter":
        self.buf += struct.pack(">h", v)
        return self

    def write_i32(self, v: int) -> "ByteWriter":
        self.buf += struct.pack(">i", v)
        return self

    def write_u32(self, v: int) -> "ByteWriter":
        self.buf += struct.pack(">I", v & 0xFFFFFFFF)
        return self

    def write_utf(self, s: str) -> "ByteWriter":
        """无长度前缀的裸 UTF-8（SerializeBinary(string) 的行为）。"""
        self.buf += s.encode("utf-8")
        return self

    def write_utf_fixed(self, s: str, n: int) -> "ByteWriter":
        raw = s.encode("utf-8")[:n]
        self.buf += raw + b"\x00" * (n - len(raw))
        return self

    def write_int_list(self, values) -> "ByteWriter":
        """int[] / List<int> -> 逐个 4 字节大端，无数量前缀。"""
        for v in values:
            self.write_i32(v)
        return self

    def to_bytes(self) -> bytes:
        return bytes(self.buf)

    def __len__(self) -> int:
        return len(self.buf)
