# -*- coding: utf-8 -*-
"""分析 Flash 版 Client.swf 加载器：解压 + 提取内部字符串（URL / 加载路径）。"""
import os
import re
import zlib

SWF = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\flash\Client.swf"


def main():
    if not os.path.exists(SWF):
        print("找不到", SWF)
        return 1
    data = open(SWF, "rb").read()
    sig = data[0:3]
    ver = data[3]
    file_len = int.from_bytes(data[4:8], "little")
    print("签名=%s 版本=%d 声明长度=%d 实际=%d"
          % (sig.decode("ascii", "ignore"), ver, file_len, len(data)))

    if sig == b"CWS":
        body = zlib.decompress(data[8:])
        raw = b"FWS" + bytes([ver]) + (8 + len(body)).to_bytes(4, "little") + body
        out = SWF.replace(".swf", "_dec.swf")
        open(out, "wb").write(raw)
        print("已解压 -> %s (%d 字节)" % (out, len(raw)))
    else:
        raw = data
        print("未压缩，直接分析")

    # 提取可打印字符串
    txt = bytes(c if 32 <= c < 127 else 46 for c in raw).decode("ascii")
    print("\n=== 可疑字符串 ===")
    pats = [
        r"https?://[A-Za-z0-9\.\-/_%?=&:]+",
        r"[A-Za-z0-9_\-/]+\.(?:swf|xml|json|txt|dat|bin)",
        r"[A-Za-z0-9_\-]+\.(?:61|taomee)\.com",
        r"(?:load|Loader|URL|url)[A-Za-z0-9_/\.:]{0,40}",
    ]
    found = set()
    for p in pats:
        for m in re.finditer(p, txt):
            s = m.group(0)
            if len(s) >= 5:
                found.add(s)
    for s in sorted(found):
        print("  ", s[:100])

    # 找连续的字母数字串（可能是类名/路径）
    print("\n=== 长字符串（>=12）===")
    longs = set(re.findall(r"[A-Za-z0-9_\.\-/]{12,}", txt))
    for s in sorted(longs)[:40]:
        print("  ", s[:90])
    return 0


if __name__ == "__main__":
    main()
