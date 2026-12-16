# -*- coding: utf-8 -*-
"""解混淆 H5 版 app.js（v2：用 Function 包装，避免破坏括号结构）。"""
import os
import subprocess
import sys

H5 = r"E:\seer研究室\客户端协议分析-2026-11-15\capture\h5"
SRC = os.path.join(H5, "app.js")
OUT = os.path.join(H5, "app_decoded.js")

RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8').trim();
// 形如 eval(EXPR) -> 取 EXPR，用 Function 求值拿到源码字符串
let body = src;
if (body.startsWith('eval(')) body = body.slice(5);
if (body.endsWith(');')) body = body.slice(0, -2);
else if (body.endsWith(')')) body = body.slice(0, -1);
try {
  const code = Function('return (' + body + ')')();
  if (typeof code === 'string') {
    process.stdout.write(code);
  } else {
    process.stderr.write('not a string: ' + typeof code);
    process.exit(2);
  }
} catch (e) {
  process.stderr.write('ERR ' + e.message);
  process.exit(3);
}
"""


def main():
    runner = os.path.join(H5, "_runner.js")
    open(runner, "w", encoding="utf-8").write(RUNNER)
    r = subprocess.run(["node", runner, SRC], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=90)
    out = r.stdout or ""
    print("输出长度:", len(out))
    if r.stderr:
        print("stderr:", r.stderr[:400])
    if len(out) < 100:
        return 1
    open(OUT, "w", encoding="utf-8").write(out)
    print("已保存:", OUT)
    print("\n--- 前 1200 字符 ---")
    print(out[:1200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
