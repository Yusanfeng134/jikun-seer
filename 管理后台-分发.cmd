@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "seer-admin" /min "C:\py312\python.exe" -X utf8 "E:\seer研究室\work\admin_server.py" --port 8765
timeout /t 2 >nul
start "" http://127.0.0.1:8765
echo 管理后台已启动：http://127.0.0.1:8765
pause