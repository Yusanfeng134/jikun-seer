# -*- coding: utf-8 -*-
"""深度解析 Flash 版帧：拆出长度头 + body，分析命令号与结构。"""
import os
import struct

CAP = r"C:\pktcap\flash_raw2\cap_090758.bin"


def load_payloads():
    d = open(CAP, "rb").read()
    pos = 0
    ups = []
    while pos + 2 <= len(d):
        ln = struct.unpack(">H", d[pos:pos + 2])[0]
        pos += 2
        if ln <= 0 or pos + ln > len(d):
            break
        pkt = d[pos:pos + ln]
        pos += ln
        if len(pkt) < 20:
            continue
        ihl = (pkt[0] & 0x0F) * 4
        if pkt[9] != 6 or len(pkt) < ihl + 20:
            continue
        tcp = pkt[ihl:]
        doff = (tcp[12] >> 4) * 4
        pl = tcp[doff:]
        if pl:
            ups.append(pl)
    return ups


def main():
    pls = load_payloads()
    print("有负载的 TCP 段: %d" % len(pls))

    # 拼接成流（因为是同一个连接，按 seq 顺序）
    stream = b"".join(pls)
    print("合并后总字节: %d" % len(stream))

    print("\n" + "=" * 74)
    print("按 [4字节长度][body] 切分帧")
    print("=" * 74)
    pos = 0
    frames = []
    while pos + 4 <= len(stream):
        ln = struct.unpack(">I", stream[pos:pos + 4])[0]
        if ln < 4 or ln > 5000:
            print("  @%d 长度异常(%d)，尝试跳过 1 字节" % (pos, ln))
            pos += 1
            continue
        if pos + ln > len(stream):
            print("  @%d 帧不完整(需要 %d, 剩余 %d)" % (pos, ln, len(stream) - pos))
            break
        body = stream[pos + 4:pos + ln]
        frames.append(body)
        pos += ln
    print("成功切出 %d 帧" % len(frames))

    print("\n" + "=" * 74)
    print("帧明细（按出现顺序）")
    print("=" * 74)
    for i, body in enumerate(frames, 1):
        print("\n[帧 %d] body=%d 字节" % (i, len(body)))
        print("  hex: %s" % body[:80].hex())
        # 尝试解析 protobuf：key = (field<<3)|wiretype
        pb = try_protobuf(body)
        if pb:
            print("  protobuf:", pb)

    print("\n" + "=" * 74)
    print("命令号猜测：body 前 4 字节分布")
    print("=" * 74)
    from collections import Counter
    c = Counter(body[:4].hex() if len(body) >= 4 else body.hex()
                for body in frames)
    for k, n in c.most_common(20):
        print("  %s x%d" % (k, n))


def try_protobuf(buf, depth=0):
    """尝试把 buf 解析为 protobuf 消息（返回字段列表）。"""
    out = []
    pos = 0
    try:
        while pos < len(buf) and len(out) < 12:
            b = buf[pos]
            pos += 1
            field = b >> 3
            wt = b & 0x07
            if field == 0 or field > 536870911:
                return None
            if wt == 0:          # varint
                v = 0
                shift = 0
                while pos < len(buf):
                    c = buf[pos]
                    pos += 1
                    v |= (c & 0x7F) << shift
                    if not (c & 0x80):
                        break
                    shift += 7
                    if shift > 63:
                        return None
                out.append("f%d=varint(%d)" % (field, v))
            elif wt == 1:        # 64-bit
                if pos + 8 > len(buf):
                    return None
                out.append("f%d=64bit(%s)" % (field, buf[pos:pos + 8].hex()))
                pos += 8
            elif wt == 2:        # length-delimited
                ln = 0
                shift = 0
                while pos < len(buf):
                    c = buf[pos]
                    pos += 1
                    ln |= (c & 0x7F) << shift
                    if not (c & 0x80):
                        break
                    shift += 7
                    if shift > 28:
                        return None
                if pos + ln > len(buf):
                    return None
                data = buf[pos:pos + ln]
                pos += ln
                printable = all(32 <= x < 127 or x in (9, 10, 13) for x in data)
                if printable and data:
                    out.append("f%d=str(%r)" % (field, data.decode("ascii", "replace")[:30]))
                else:
                    out.append("f%d=bytes(%d:%s)" % (field, ln, data[:16].hex()))
            elif wt == 5:        # 32-bit
                if pos + 4 > len(buf):
                    return None
                out.append("f%d=32bit(%s)" % (field, buf[pos:pos + 4].hex()))
                pos += 4
            else:
                return None
    except Exception:  # noqa: BLE001
        return None
    return out if out else None


if __name__ == "__main__":
    main()
