# -*- coding: utf-8 -*-
"""解析 H5 wasm 的数据段，提取字符串。

对 60MB 的 wasm 做轻量解析：扫描可打印序列，过滤出有意义的字符串。
"""
import os
import re

H5 = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\h5"
SRC = os.path.join(H5, "seer.wasm.gz")


def main():
    d = open(SRC, "rb").read()
    print("wasm: %.1f MB" % (len(d) / 1024 / 1024))

    # 提取所有长度 >= 6 的可打印 ASCII 串
    strings = re.findall(rb"[\x20-\x7e]{6,}", d)
    print("可打印串总数:", len(strings))

    # 分类
    urls = []
    ips = []
    protos = []
    peaks = []
    for s in strings:
        t = s.decode("ascii", "ignore")
        if "://" in t and ("61.com" in t or "seer" in t.lower()):
            urls.append(t)
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}:\d{2,5}", t):
            ips.append(t)
        if re.search(r"\b45\d{3}\b", t):
            protos.append(t)
        if "peak" in t.lower() or "jihad" in t.lower():
            peaks.append(t)

    print("\n=== 含 61.com/seer 的 URL ===")
    for u in sorted(set(urls))[:25]:
        print("  ", u[:110])

    print("\n=== IP:端口 ===")
    for u in sorted(set(ips))[:20]:
        print("  ", u)

    print("\n=== 含 45xxx 的串 ===")
    for u in sorted(set(protos))[:25]:
        print("  ", u[:110])

    print("\n=== peak/jihad 相关 ===")
    for u in sorted(set(peaks))[:25]:
        print("  ", u[:110])

    print("\n=== 所有域名（.com 结尾）===")
    doms = set()
    for s in strings:
        t = s.decode("ascii", "ignore")
        for m in re.finditer(r"[a-z0-9\-\.]+\.(?:com|net|org|cn)", t):
            doms.add(m.group(0))
    for x in sorted(doms)[:40]:
        print("  ", x)
    return 0


if __name__ == "__main__":
    main()
