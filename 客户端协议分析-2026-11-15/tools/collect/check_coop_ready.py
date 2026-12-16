# -*- coding: utf-8 -*-
"""双号互配就绪检查：能不能跑，缺什么。只读，不联网。"""
import os
import sys

sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect")
sys.path.insert(0, r"E:\seer研究室\客户端协议分析-2026-11-15\tools")


def main():
    import multi_runner
    print("=== 凭据盘点 ===")
    auths = multi_runner.find_auths(log=lambda m: print("  [去重] " + m))
    uids = sorted({str(a.get("uid")) for a in auths})
    for a in auths:
        print("  uid=%s  文件=%s" % (a.get("uid"),
                                     os.path.basename(a.get("_file", ""))))
    print("\n独立账号数：%d" % len(uids))

    print("\n=== 互配前提 ===")
    ok = True
    if len(uids) >= 2:
        print("  [OK] 有 %d 个独立 uid，可以互配" % len(uids))
    else:
        ok = False
        print("  [缺] 只有 %d 个独立 uid，互配至少需要 2 个" % len(uids))
        print("       下一步：python grab_account.py --slot 2")
        print("       再用【另一个号】分别在登录器登录一次（不要用同一个号）")

    # 运行中的对战国
    try:
        from account_lock import sibling_processes
        procs = sibling_processes()
        if procs:
            print("  [注意] 当前有 %d 个对战国在跑（pid %s），互配前必须先停掉，"
                  "否则新进程会被账号锁拒绝" % (len(procs), ", ".join(map(str, procs))))
        else:
            print("  [OK] 当前没有对战国在跑")
    except Exception as e:  # noqa: BLE001
        print("  [警告] 进程检查失败：%s" % e)

    print("\n=== 结论 ===")
    if ok:
        print("  可以跑：python run_multi.py --coop --mode 2 --seconds 900")
    else:
        print("  还不能跑：缺第二个独立账号")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
