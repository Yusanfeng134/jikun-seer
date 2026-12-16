# -*- coding: utf-8 -*-
"""深入分析 45963：官方发了 361 次，我们只发 7 次。这是什么？"""
import collections
import glob
import json
import os

CAP = r"E:\seer研究室\客户端协议分析-2026-11-15\capture"


def load(p):
    out = []
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def main():
    for p in sorted(glob.glob(os.path.join(CAP, "frames*.jsonl"))):
        fr = load(p)
        c = [f for f in fr if f.get("dir") == "C" and int(f.get("cmd") or 0) == 45963]
        if not c:
            continue
        print("=" * 70)
        print(os.path.basename(p), " 45963 帧数:", len(c), "/ 总C2S",
              len([f for f in fr if f.get("dir") == "C"]))
        # 解析 body: 00000002 [00000001] [entity?]  -> 8字节后缀
        pref = collections.Counter()
        sufs = collections.Counter()
        for f in c:
            b = str(f.get("body_hex") or "")
            if len(b) >= 16:
                pref[b[:8]] += 1
                sufs[b[8:24]] += 1
        print("  前4字节(hex前8位)分布:", dict(pref.most_common(5)))
        print("  第2个32位字段(unique):", len(sufs))
        print("  样例:", [str(f.get("body_hex")) for f in c[:5]])
        # 是否和 9908 相关（9908 body 出现过同样值）
        n9908 = [f for f in fr if f.get("dir") == "C" and int(f.get("cmd") or 0) == 9908]
        print("  9908 帧数:", len(n9908), " 样例:", [str(f.get("body_hex")) for f in n9908[:5]])
        # 46046
        n46046 = [f for f in fr if f.get("dir") == "C" and int(f.get("cmd") or 0) == 46046]
        print("  46046 帧数:", len(n46046))
        # 按位置看 45963 在登录后的分布
        idx1001 = next((i for i, f in enumerate(fr)
                        if f.get("dir") == "S" and int(f.get("cmd") or 0) == 1001
                        and int(f.get("len") or 0) > 1000), -1)
        print("  S2C 1001 位置:", idx1001)
        after = [f for f in fr[idx1001:idx1001 + 60] if f.get("dir") == "C"] if idx1001 >= 0 else []
        print("  1001 之后前 60 帧里的 C2S:", collections.Counter(
            int(f.get("cmd")) for f in after).most_common(8))


if __name__ == "__main__":
    main()
