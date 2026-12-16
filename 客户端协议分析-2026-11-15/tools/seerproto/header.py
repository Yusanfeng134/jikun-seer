"""17 字节封包头 + 滚动校验字。

依据反编译（out\\socket-types\\socket_SocketEncryptImpl.cs）：
  packHead (:395-422)
      num = body.Length + 17
      WriteUnsignedInt(num)        -> BE32 总长
      WriteBytes("1")              -> 1 字节 0x31
      WriteUnsignedInt(commandID)  -> BE32 命令
      WriteUnsignedInt(userID)     -> BE32
      WriteSignedInt(_result)      -> BE32 第 5 字段
  parseData (:424-467)
      HeadInfo(data) 依次读 version(1字节) / cmdID / userID / result
      if (result > 1000) -> 报错并丢弃
      if (cmdID in {1001, 41463, 42387}) -> _result = result; reconnectKey = result

所以第 5 字段是**双关**的：
  C2S = 客户端算出的滚动校验字
  S2C = 服务端填的 result 结果码（0 = 正常）
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .codec import ByteReader

HEAD_LEN = 17
VERSION = b"1"           # 0x31
PACKAGE_MAX = 8388608    # 8 MiB，见 :85
VERSION_RESET_CMDS = (1001, 41463, 42387)   # 这些响应的 result 会重置校验字状态


@dataclass
class Header:
    length: int          # 声明总长（含 17 字节头）
    version: int         # 1 字节，正常 0x31
    cmd: int             # BE32
    user_id: int         # BE32
    result: int          # C2S=校验字 / S2C=结果码（有符号）

    @property
    def body_len(self) -> int:
        return self.length - HEAD_LEN

    @property
    def is_ok(self) -> bool:
        """S2C 判定：result <= 1000 视为正常（客户端就是这么写的，不是 ==0）。"""
        return self.result <= 1000

    def name(self) -> str | None:
        from . import commands
        return commands.name_of(self.cmd)


def decode_header(data: bytes) -> Header:
    """解析一个包头。

    `data` 可以是完整帧的前 17 字节，也可以是"剥掉 4 字节长度后的 13 字节"。
    长度字段优先取自输入（若给了 17 字节），否则退化为 HEAD_LEN。
    """
    length = HEAD_LEN
    if len(data) >= HEAD_LEN:
        length = struct.unpack(">I", data[:4])[0]
        data = data[4:HEAD_LEN]
    if len(data) < 13:
        raise ValueError("头部不足 13 字节，实际 %d" % len(data))
    r = ByteReader(data)
    version = r.read_u8()
    cmd = r.read_u32()
    user_id = r.read_u32()
    result = r.read_i32()
    return Header(length=length, version=version, cmd=cmd, user_id=user_id,
                  result=result)


def encode_header(cmd: int, user_id: int, body_len: int, result: int = 0) -> bytes:
    """构造 17 字节头。`result` 在 C2S 方向应传校验字（见 ChecksumState.next）。"""
    total = body_len + HEAD_LEN
    if not (HEAD_LEN <= total <= PACKAGE_MAX):
        raise ValueError("总长越界：%d" % total)
    return (
        struct.pack(">I", total)
        + VERSION
        + struct.pack(">I", cmd & 0xFFFFFFFF)
        + struct.pack(">I", user_id & 0xFFFFFFFF)
        + struct.pack(">i", result)
    )


class ChecksumState:
    """C2S 滚动校验字。

    公式（socket_SocketEncryptImpl.cs:407-420）：
        xor = 正文所有字节 XOR
        _result = _result - _result / 3 + 113 + bodyLen % 17 + cmdID % 23 + xor + 7
    其中 `/` 是 C# 整数除法（向零截断）。

    注意：
      * 这是**有状态**的，跨包递推；初值 0
      * cmdID <= 1000 时客户端写 0 且**不更新** _result
      * 收到 cmdID ∈ {1001, 41463, 42387} 的响应后，_result 被服务端 result 覆盖
    """

    def __init__(self, initial: int = 0):
        self.value = int(initial)

    @staticmethod
    def _csharp_div(a: int, b: int) -> int:
        """C# int 除法：向零截断（Python 的 // 是向下取整，负值不同）。"""
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b >= 0) else -q

    @staticmethod
    def xor_of(body: bytes) -> int:
        v = 0
        for b in body:
            v ^= b & 0xFF
        return v

    def next(self, cmd: int, body: bytes) -> int:
        """推进一个 C2S 包，返回该包头部该写的值。"""
        if cmd <= 1000:
            return 0
        self.value = (
            self.value
            - self._csharp_div(self.value, 3)
            + 113
            + (len(body) % 17)
            + (cmd % 23)
            + self.xor_of(body)
            + 7
        )
        # 客户端用的是 int32 语义
        self.value &= 0xFFFFFFFF
        if self.value >= 0x80000000:
            self.value -= 0x100000000
        return self.value

    def observe_response(self, hdr: Header) -> None:
        """喂入一个 S2C 包头：只有 1001/41463/42387 会重置状态。"""
        if hdr.cmd in VERSION_RESET_CMDS:
            self.value = hdr.result


def build_packet(cmd: int, user_id: int, body: bytes, state: ChecksumState | None = None) -> bytes:
    """构造一个完整 C2S 包（头 + 正文）。`state` 为 None 时校验字写 0（仅用于离线对照）。"""
    if state is None:
        ck = 0
    else:
        ck = state.next(cmd, body)
    return encode_header(cmd, user_id, len(body), ck) + body


# ============================================================================
# 第二套校验公式：登录网关连接（socket.SocketImpl）
#
#   socket_SocketImpl.cs:520-543  packHead
#       m_result = m_result - m_result/7 + 147 + (bodyLen + 17) % 21 + cmdID % 13 + xor(body)
#   注意：没有末尾的 +7，除数/常量都与游戏服不同，**不能混用**。
#
#   实际影响：网关侧只用 103/105/106/108/109/111 这些 cmdID ≤ 1000 的命令，
#   而两套实现都在 `commandID > 1000` 才算校验字，所以网关包 @13 **恒为 0**，
#   m_result 永远不更新。这里仍实现出来，便于将来出现 >1000 的网关命令时直接可用。
# ============================================================================

GATEWAY_HEAD_LEN = 17


class GatewayChecksumState:
    """登录网关（SocketImpl）的滚动校验字。"""

    def __init__(self, initial: int = 0):
        self.value = int(initial)

    @staticmethod
    def _csharp_div(a: int, b: int) -> int:
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b >= 0) else -q

    @staticmethod
    def xor_of(body: bytes) -> int:
        v = 0
        for b in body:
            v ^= b & 0xFF
        return v

    def next(self, cmd: int, body: bytes) -> int:
        if cmd <= 1000:
            return 0
        self.value = (
            self.value
            - self._csharp_div(self.value, 7)
            + 147
            + ((len(body) + GATEWAY_HEAD_LEN) % 21)
            + (cmd % 13)
            + self.xor_of(body)
        )
        self.value &= 0xFFFFFFFF
        if self.value >= 0x80000000:
            self.value -= 0x100000000
        return self.value


# ============================================================================
# 登录成功判定（与客户端一致）
# ============================================================================
# parseData: result > 1000 -> 走 error 队列，业务成功回调根本不触发。
# 所以 success ⇔ result <= 1000（不是 == 0）。
def is_success(result: int) -> bool:
    return result <= 1000


# 客户端每 10 秒发一次 SYSTEM_TIME(1002) 心跳，每 5 分钟发一次 GET_SESSION_KEY(1016)，
# 两者 cmdID 都 > 1000，都会推进 _result。外部伪造发包必须与客户端严格同序，否则立刻对不上。
HEARTBEAT_CMD = 1002
HEARTBEAT_INTERVAL_S = 10
SESSION_REFRESH_CMD = 1016
SESSION_REFRESH_INTERVAL_S = 300
