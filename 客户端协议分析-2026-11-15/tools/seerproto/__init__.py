"""赛尔号客户端协议参考实现（静态反编译结论的代码化）。

依据：`客户端背包与战斗接口分析报告.md` §1/§2/§3/§4/§5
本包只做**编解码**，不含任何发包/联网逻辑。

关键事实（全部来自反编译，不是猜测）：
  * 帧 = 17 字节头 + 正文
  * 头 = BE32 总长 | 1 字节版本(0x31) | BE32 命令 | BE32 userID | BE32 第5字段
  * 所有多字节整数都是**大端**（ByteConverter 的 littleEndian 参数含义是反的）
  * 第 5 字段双关：C2S 方向是滚动校验字；S2C 方向是 result 结果码（>1000 视为错误）
  * 无加密、无压缩
"""

from . import commands
from .codec import ByteReader, ByteWriter
from .header import HEAD_LEN, Header, ChecksumState, GatewayChecksumState, decode_header, encode_header, is_success
from .framing import Frame, FrameDecoder, FrameError, iter_frames
from . import bags, peak, battle, kvalue

__all__ = [
    "commands",
    "ByteReader",
    "ByteWriter",
    "HEAD_LEN",
    "Header",
    "ChecksumState",
    "GatewayChecksumState",
    "decode_header",
    "encode_header",
    "is_success",
    "Frame",
    "FrameDecoder",
    "FrameError",
    "iter_frames",
    "bags",
    "peak",
    "battle",
    "kvalue",
]

__version__ = "0.1.0"
