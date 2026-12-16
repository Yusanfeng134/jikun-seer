# -*- coding: utf-8 -*-
"""解析 ABC 完整结构：常量池 + 方法体，定位 encode32 的字节码。

ABC 结构：
  [minor u16][major u16]
  constant_pool: int/uint/double/string/namespace/ns_set/multiname
  method_count + method_info[]
  metadata_count
  class_count + instance_info[] + class_info[]
  script_count + script_info[]
  method_body_count + body_info[]
"""
import os
import struct
import zlib

FLASH = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash"
OUT = r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect\abc_dump"

KEYWORDS = {"encode32", "decode32", "encode64low", "encode64high",
            "decode64low", "decode64high", "HEAD_LENGTH", "PACKAGE_MAX",
            "MSG_FIRST_TOKEN_LEN", "sendByteArr", "receiveFunc",
            "processFun", "SocketHelper"}


def load(name):
    p = os.path.join(FLASH, name)
    d = open(p, "rb").read()
    if d[:3] == b"CWS":
        return zlib.decompress(d[8:])
    if d[:3] == b"FWS":
        return d
    i = d.find(b"\x78\xda")
    if 0 <= i <= 16:
        return d[:i] + zlib.decompress(d[i:])
    return d


class Reader:
    def __init__(self, buf, pos=0):
        self.buf = buf
        self.pos = pos

    def u8(self):
        v = self.buf[self.pos]
        self.pos += 1
        return v

    def u16(self):
        v = struct.unpack("<H", self.buf[self.pos:self.pos + 2])[0]
        self.pos += 2
        return v

    def u30(self):
        v = 0
        for i in range(5):
            b = self.buf[self.pos + i] if self.pos + i < len(self.buf) else 0
            v |= (b & 0x7F) << (7 * i)
            if not (b & 0x80):
                self.pos += i + 1
                return v
        self.pos += 5
        return v

    def s32(self):
        v = self.u30()
        # ABC 的 s32 是变长补码，这里用近似
        return v

    def bytes(self, n):
        v = self.buf[self.pos:self.pos + n]
        self.pos += n
        return v

    def dbl(self):
        v = struct.unpack("<d", self.buf[self.pos:self.pos + 8])[0]
        self.pos += 8
        return v

    def string(self):
        n = self.u30()
        return self.bytes(n)


def find_abc(body):
    """返回 (abc_start, abc_len)。"""
    nbits = body[8] >> 3
    rectbytes = (5 + nbits * 4 + 7) // 8
    pos = 8 + rectbytes + 4
    while pos + 2 <= len(body):
        v = struct.unpack("<H", body[pos:pos + 2])[0]
        code = v >> 6
        length = v & 0x3F
        p = pos + 2
        if length == 0x3F:
            length = struct.unpack("<I", body[p:p + 4])[0]
            p += 4
        if code == 82:
            return p, length
        if code == 0:
            break
        pos = p + length
    return None, None


def main():
    os.makedirs(OUT, exist_ok=True)
    body = load("RobotCoreDLL_dec.swf")
    st, ln = find_abc(body)
    print("DoABC @ %d len=%d" % (st, ln))
    d = body[st:st + ln]
    # flags + name
    flags = struct.unpack("<I", d[:4])[0]
    pos = 4
    name = b"?"
    if flags & 1:
        e = d.find(b"\x00", pos)
        name = d[pos:e]
        pos = e + 1
    print("ABC name: %r" % name.decode("utf-8", "replace"))

    r = Reader(d, pos)
    minor = r.u16()
    major = r.u16()
    print("version %d.%d" % (major, minor))

    # ---- 常量池 ----
    n = r.u30()
    ints = [r.s32() for _ in range(max(0, n - 1))]
    n = r.u30()
    uints = [r.u30() for _ in range(max(0, n - 1))]
    n = r.u30()
    doubles = [r.dbl() for _ in range(max(0, n - 1))]
    n = r.u30()
    strings = [r.string() for _ in range(max(0, n - 1))]
    n = r.u30()
    namespaces = [(r.u8(), r.u30()) for _ in range(max(0, n - 1))]
    n = r.u30()
    nssets = [[r.u30() for _ in range(r.u30())] for _ in range(max(0, n - 1))]
    n = r.u30()
    multinames = []
    for _ in range(max(0, n - 1)):
        kind = r.u8()
        if kind in (0x07, 0x0D):
            multinames.append((kind, r.u30(), None))
        elif kind in (0x0F, 0x10):
            multinames.append((kind, r.u30(), None))
        else:
            multinames.append((kind, r.u30(), r.u30()))

    print("常量: int=%d uint=%d double=%d string=%d ns=%d nsset=%d mn=%d"
          % (len(ints), len(uints), len(doubles), len(strings),
             len(namespaces), len(nssets), len(multinames)))

    # ---- 方法 ----
    n = r.u30()
    print("method_count: %d" % n)
    methods = []
    for _ in range(n):
        pc = r.u30()
        rt = r.u30()
        np = r.u30()
        params = [r.u30() for _ in range(np)]
        rn = r.u30()
        flags_m = r.u8()
        opts = None
        if flags_m & 0x08:
            rc = r.u30()
            regs = [(r.u30(), r.u8()) for _ in range(rc)]
            opts = regs
        methods.append({"param_count": pc, "return": rt,
                        "params": params, "name": rn})
    print("方法参数解析完成")

    n = r.u30()
    metadatas = [r.string() for _ in range(max(0, n - 1))]
    print("metadata: %d" % len(metadatas))

    # 类
    n = r.u30()
    for _ in range(n):
        r.u30()
        r.u30()
        flags_c = r.u8()
        nsb = r.u30()
        nmc = r.u30()
        if nsb:
            r.u30()
        if nmc:
            r.u30()
        ni = r.u30()
        for _ in range(ni):
            r.u30()
            r.u30()
            r.u8()
            r.u30()
        ne = r.u30()
        for _ in range(ne):
            r.u30()
            r.u30()
            r.u30()
            r.u8()
    print("class 解析完成")

    nc = r.u30()
    print("class_count: %d" % nc)
    for _ in range(nc):
        r.u30()
        r.u30()
    print("class_info 解析完成")

    ns = r.u30()
    print("script_count: %d" % ns)
    for _ in range(ns):
        r.u30()
        r.u30()
    print("script_info 解析完成")

    n = r.u30()
    print("method_body_count: %d" % n)

    # 保存所有 body 的字节码
    idx = 0
    found = []
    while idx < n and r.pos < len(d) - 6:
        try:
            mb = r.u30()          # method index
            max_stack = r.u30()
            max_local = r.u30()
            init_scope = r.u30()
            max_scope = r.u30()
            code_len = r.u30()
            code = r.bytes(code_len)
            exc_count = r.u30()
            for _ in range(exc_count):
                r.u30(); r.u30(); r.u30(); r.u30(); r.u30()
            trait_count = r.u30()
            for _ in range(trait_count):
                rn2 = r.u30()
                tk = r.u8()
                if tk & 0x0F == 0x00:
                    r.u30()
                    if r.u30() == 1:
                        r.u30(); r.u30()
                elif tk & 0x0F == 0x01:
                    r.u30(); r.u30()
                elif tk & 0x0F == 0x02:
                    r.u30(); r.u30(); r.u30()
                elif tk & 0x0F == 0x03:
                    r.u30(); r.u30()
                elif tk & 0x0F == 0x04:
                    r.u30(); r.u30(); r.u30()
                else:
                    r.u30()
                if tk & 0x40:
                    r.u30()
        except Exception:  # noqa: BLE001
            break

        # 检查这个方法名是否是关键词
        if mb < len(methods):
            name_idx = methods[mb]["name"]
            if 0 <= name_idx < len(strings) + 1:
                sn = strings[name_idx - 1] if name_idx > 0 else b""
                if sn in KEYWORDS or any(k in sn for k in
                                         (b"encode", b"decode",
                                          b"Socket", b"send")):
                    found.append((mb, sn, code))
                    try:
                        with open(os.path.join(
                                OUT, "m%04d_%s.bin"
                                % (mb, sn.decode("ascii", "replace"))),
                                "wb") as f:
                            f.write(code)
                    except Exception:  # noqa: BLE001
                        pass
        idx += 1

    print("\n" + "=" * 70)
    print("找到 %d 个相关方法体" % len(found))
    print("=" * 70)
    for mb, sn, code in found:
        print("  method[%d] %-24s  %d 字节"
              % (mb, sn.decode("ascii", "replace"), len(code)))
    print("\n字节码已保存到: %s" % OUT)


if __name__ == "__main__":
    main()
