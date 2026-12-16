# -*- coding: utf-8 -*-
"""把 0x6c 帧按 protobuf varint 解码，看能否得到技能 ID。"""
import struct

CAP = r"C:\pktcap\flash_auto\cap_091845.bin"
KNOWN_SKILLS = {28435, 28436, 36842, 36846, 16961, 23836, 16959,
                38393, 29351, 38008, 38009, 38010, 37512, 37513,
                32929, 38391, 38392, 38393, 38423}


def frames():
    d = open(CAP, "rb").read()
    pos = 0
    stream = b""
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
        stream += tcp[doff:]
    out = []
    i = 0
    while i + 4 <= len(stream):
        fl = struct.unpack(">I", stream[i:i + 4])[0]
        if fl < 4 or fl > 8000 or i + fl > len(stream):
            i += 1
            continue
        out.append(stream[i + 4:i + fl])
        i += fl
    return out


def read_varint(buf, pos):
    """读一个 varint，返回 (value, newpos)。"""
    result = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift > 35:
            return None, pos
    return None, pos


def parse_protobuf(buf, start=8):
    """从 start 起尝试解析 protobuf 字段。"""
    fields = []
    pos = start
    while pos < len(buf):
        # 读 tag
        if buf[pos] == 0x6c or buf[pos] == 0x83:
            # 已到尾部结构
            break
        tag, pos = read_varint(buf, pos)
        if tag is None:
            break
        field = tag >> 3
        wt = tag & 7
        if field == 0:
            break
        if wt == 0:
            v, pos = read_varint(buf, pos)
            if v is None:
                break
            fields.append((field, "varint", v))
        elif wt == 2:
            ln, pos = read_varint(buf, pos)
            if ln is None or pos + ln > len(buf):
                break
            fields.append((field, "bytes", buf[pos:pos + ln].hex()))
            pos += ln
        elif wt == 5:
            if pos + 4 > len(buf):
                break
            fields.append((field, "32bit", buf[pos:pos + 4].hex()))
            pos += 4
        elif wt == 1:
            if pos + 8 > len(buf):
                break
            fields.append((field, "64bit", buf[pos:pos + 8].hex()))
            pos += 8
        else:
            break
    return fields


def main():
    fs = frames()

    print("=" * 78)
    print("一、0x6c 帧按 protobuf 解析")
    print("=" * 78)
    for i, f in enumerate(fs, 1):
        if not f or f[0] != 0x6c:
            continue
        print("\n[帧 %d] len=%d" % (i, len(f)))
        print("  hex: %s" % f.hex())
        fields = parse_protobuf(f, 8)
        for fld, typ, val in fields:
            print("    field %d (%s) = %s" % (fld, typ, val))
            # 检查是否是已知技能
            if isinstance(val, int) and val in KNOWN_SKILLS:
                print("      *** 匹配已知技能 %d ***" % val)
        if not fields:
            print("    (解析失败)")

    print("\n" + "=" * 78)
    print("二、pos9 起手按 varint 直接解码")
    print("=" * 78)
    for i, f in enumerate(fs, 1):
        if not f or f[0] != 0x6c or len(f) < 12:
            continue
        v, p = read_varint(f, 9)
        raw = f[9:12].hex()
        print("  帧%2d  pos9起 bytes=%s  -> varint=%s"
              % (i, raw, v))
        if v in KNOWN_SKILLS:
            print("         *** 匹配已知技能 ***")


if __name__ == "__main__":
    main()
