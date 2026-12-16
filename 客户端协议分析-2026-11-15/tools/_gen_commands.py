"""从 out/cmdtable/CommandID-all.csv 重新生成 seerproto/commands.py。

用法：
    C:\\pvp-train\\venv\\Scripts\\python.exe tools\\_gen_commands.py

什么时候需要重跑：客户端热更后重新 dump 了主程序集、并重新导出了 CommandID-all.csv。
建议同时记录来源程序集的 SHA-256（写在生成的常量表头部注释里，便于版本追溯）。
"""

import csv
import hashlib
import io
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(_HERE, os.pardir, "out", "cmdtable", "CommandID-all.csv")
OUT = os.path.join(_HERE, "seerproto", "commands.py")
ASM = r"C:\pvp-train\asm_exact\full_23_29409280.dll"


def sha256_of(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def main():
    rows = list(csv.DictReader(open(CSV, encoding="utf-8-sig")))
    sha = sha256_of(ASM) if os.path.exists(ASM) else "unknown"

    out = io.StringIO()
    out.write('"""CommandID 常量表（自动生成，勿手改）。\n\n')
    out.write("来源：反编译 CommandID 类 -> out/cmdtable/CommandID-all.csv\n")
    out.write("程序集：%s\n" % ASM)
    out.write("SHA-256：%s\n" % sha)
    out.write("重新生成：python tools/_gen_commands.py\n")
    out.write('"""\n\n')
    out.write("BY_VALUE = {\n")
    for r in sorted(rows, key=lambda x: int(x["Value"])):
        out.write("    %d: %r,\n" % (int(r["Value"]), r["Name"]))
    out.write("}\n\nBY_NAME = {v: k for k, v in BY_VALUE.items()}\n\n")
    out.write("def name_of(cmd):\n    return BY_VALUE.get(cmd)\n\n\n")
    out.write("def value_of(name):\n    return BY_NAME.get(name)\n")
    open(OUT, "w", encoding="utf-8").write(out.getvalue())
    print("wrote %s (%d 条) sha256=%s" % (OUT, len(rows), sha[:16]))


if __name__ == "__main__":
    main()
