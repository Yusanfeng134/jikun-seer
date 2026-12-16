@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PY=C:\py312\python.exe
echo === telemetry selfcheck: peak_poll ===
"%PY%" "C:\pktcap\client\peak_poll.py" --selfcheck
if errorlevel 1 goto fail
echo.
echo === telemetry selfcheck: flash_bot ===
set FLASH_TEL_SELFTEST=1
"%PY%" "%~dp0work\flash_bot.py"
if errorlevel 1 goto fail
echo.
echo [OK] telemetry selftest all passed
pause
exit /b 0
:fail
echo.
echo [FAIL] telemetry selftest failed
pause
exit /b 1
