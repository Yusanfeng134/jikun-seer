"""一码一包：发卡时用客户激活码加密脚本包，产出可直接分发的 zip。

用法：
    python issue_keys.py --days 30 --pack "E:\\...\\实验室均衡阵容V67" --zip out.zip
"""

import io
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import licensing            # noqa: E402
import script_crypt as sc   # noqa: E402
import licenses             # noqa: E402


def make_bundle(days=30, pkg_dir="", out_zip="", machine="", uid="",
                features="all", note=""):
    code = licensing.make_key(days, features, machine, uid)
    files = []
    if pkg_dir and os.path.isdir(pkg_dir):
        name = os.path.basename(pkg_dir.rstrip("\\/"))
        sfe = os.path.join(HERE, "_tmp_%s.sfe" % name)
        sc.pack(pkg_dir, sfe, license_code=code)   # 用客户码加密
        files.append((sfe, "scripts/%s.sfe" % name))
    try:
        licenses.record(code, days, machine=machine, uid=uid, features=features)
    except Exception:                            # noqa: BLE001
        pass
    out_zip = out_zip or os.path.join(os.path.dirname(HERE),
                                      "dist_%s.zip" % code.replace("SF-", "")[:10])
    readme = (
        "sanfeng巅峰助手 授权包\n"
        "======================\n\n"
        "激活码：%s\n"
        "有效期：%d 天（功能：%s）\n"
        "机器码绑定：%s\n\n"
        "使用方法：\n"
        "1. 解压本包\n"
        "2. 把 scripts 下的 .sfe 文件放到 客户端目录\\data\\seer_cfg\\Peak\\\n"
        "3. 启动 sanfeng.exe，把上面的激活码粘贴到激活窗口\n"
        "4. 激活后脚本自动解密可用\n\n"
        "%s\n"
        % (code, days, features,
           ("已绑定机器 " + machine) if machine else "未绑定机器（任意机器可用）",
           note)
    ).encode("utf-8")
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("激活码.txt", readme)
        for src, arc in files:
            zf.write(src, arc)
            os.remove(src)
    return code, out_zip


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--pack", default="", help="要加密的方案目录")
    ap.add_argument("--zip", default="", help="输出 zip 路径")
    ap.add_argument("--machine", default="")
    ap.add_argument("--uid", default="")
    ap.add_argument("--features", default="all")
    ap.add_argument("--count", type=int, default=1, help="批量发卡时重复次数")
    a = ap.parse_args()
    for i in range(max(1, a.count)):
        code, zp = make_bundle(a.days, a.pack, a.zip if a.count == 1 else "",
                               a.machine, a.uid, a.features)
        print("第 %d 张：%s" % (i + 1, code))
        print("   授权包：%s（%.1f KB）" % (zp, os.path.getsize(zp) / 1024))


if __name__ == "__main__":
    main()
