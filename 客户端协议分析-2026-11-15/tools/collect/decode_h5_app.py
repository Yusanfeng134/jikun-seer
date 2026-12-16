# -*- coding: utf-8 -*-
"""解混淆 H5 版 app.js（JSFuck 风格打包器）。

结构：eval(function(){function Z(Z){...} ... }(...))
用字符串替换表把紧凑编码还原成可读 JS。
做法：用 Node.js 执行解包器但拦截 eval，拿到真实源码。
"""
import os
import re
import subprocess
import sys

H5 = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\h5"
SRC = os.path.join(H5, "app.js")
OUT = os.path.join(H5, "app_decoded.js")


def find_node():
    for c in ("node", r"C:\Program Files\nodejs\node.exe",
              r"C:\Program Files (x86)\nodejs\node.exe"):
        try:
            r = subprocess.run([c, "--version"], capture_output=True, text=True,
                               timeout=5)
            if r.returncode == 0:
                return c
        except Exception:  # noqa: BLE001
            continue
    return None


def main():
    node = find_node()
    print("Node:", node)
    if not node:
        print("没有 Node.js，改用纯 Python 的替换表还原")
        return fallback()

    src = open(SRC, encoding="utf-8", errors="replace").read()
    # 把 eval(...) 换成 console.log(...)，执行后拿到明文
    if src.startswith("eval("):
        patched = "globalThis.__out=" + src[5:].rstrip().rstrip(";")
        patched = ("try{" + patched +
                   "}catch(e){globalThis.__out='ERR:'+e.message};"
                   "process.stdout.write(String(globalThis.__out));")
    else:
        print("不是预期格式，首 80 字符:", src[:80])
        return 1

    tmp = os.path.join(H5, "_unpack.js")
    open(tmp, "w", encoding="utf-8").write(patched)
    r = subprocess.run([node, tmp], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    out = r.stdout or ""
    print("解包结果长度:", len(out))
    if r.stderr:
        print("stderr:", r.stderr[:300])
    if len(out) < 100:
        print("输出过短，可能失败")
        return 1
    open(OUT, "w", encoding="utf-8").write(out)
    print("已保存:", OUT)
    print("\n--- 前 800 字符 ---")
    print(out[:800])
    return 0


def fallback():
    print("需要 Node.js 解包")
    return 1


if __name__ == "__main__":
    sys.exit(main())
