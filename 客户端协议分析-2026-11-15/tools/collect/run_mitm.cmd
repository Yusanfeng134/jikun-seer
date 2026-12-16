@echo off
chcp 936 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "E:\seer研究室\客户端协议分析-2026-11-15\tools\collect\mitm_proxy.ps1" -Port 8899 > "C:\pktcap\mitm\run.log" 2>&1
