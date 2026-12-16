@echo off
set PYTHONIOENCODING=utf-8
echo 启动 sanfeng 管理后台（含「埋点分析」页）...
start "sanfeng 管理后台" /min "C:\py312\python.exe" "E:\seer研究室\客户端协议分析-2026-11-15\tools\collect\dashboard.py" --port 8765
timeout /t 3 >nul
start "" http://127.0.0.1:8765
echo 已打开 http://127.0.0.1:8765（若端口被已开启的后台占用，请先关闭旧后台）
pause
