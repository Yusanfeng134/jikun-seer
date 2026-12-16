@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
"C:\py312\python.exe" "C:\pktcap\client\tel_report.py" %*
if "%~1"=="" pause
