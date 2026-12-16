# -*- coding: utf-8 -*-
"""搜索 雷小伊 / 赛尔号 客户端安装目录与配置文件。"""
import os

ROOTS = [os.path.join(os.path.splitdrive(os.environ.get("SystemDrive", "C:"))[0] + "\\", x) for x in ("",)]
CAND = [
    "C:\\", "D:\\", "E:\\",
    "C:\\Program Files", "C:\\Program Files (x86)",
    "C:\\Users", "C:\\Users\\陈富楚", "C:\\Users\\陈富楚\\AppData",
    "C:\\Users\\陈富楚\\AppData\\Local", "C:\\Users\\陈富楚\\AppData\\Roaming",
    "C:\\Users\\陈富楚\\Desktop", "C:\\Users\\陈富楚\\Downloads",
    "D:\\", "E:\\",
]
KEY_DIRS = ("雷小伊", "雷小", "xiaoyi", "leixiaoyi", "seer", "赛尔", "SeerHelp")
KEY_FILES = ("*.exe", "*.ini", "*.json", "*.xml", "*.db", "*.dat", "*.log")

hits = []
for d in CAND:
    if not os.path.isdir(d):
        continue
    try:
        for e in os.scandir(d):
            try:
                n = e.name
                low = n.lower()
                if e.is_dir() and any(k.lower() in low for k in KEY_DIRS):
                    hits.append(("DIR", e.path))
                elif e.is_file() and any(k.lower() in low for k in KEY_DIRS):
                    hits.append(("FILE", e.path))
            except OSError:
                pass
    except OSError:
        pass

print("== 顶层命中 ==")
for kind, p in hits[:60]:
    print(kind, p)

# 深度扫描命中目录里的配置/日志
print("== 配置/日志候选 ==")
seen = set()
for kind, p in hits:
    if kind != "DIR":
        continue
    for base, dirs, files in os.walk(p):
        depth = base[len(p):].count(os.sep)
        if depth > 3:
            dirs[:] = []
            continue
        for f in files:
            low = f.lower()
            if low.endswith((".ini", ".json", ".xml", ".db", ".dat", ".log",
                             ".txt", ".cfg", ".config")) or low.endswith(".exe"):
                fp = os.path.join(base, f)
                if fp not in seen:
                    seen.add(fp)
                    print("%8d %s" % (os.path.getsize(fp) if os.path.exists(fp) else -1, fp))
