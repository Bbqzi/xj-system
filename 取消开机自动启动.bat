@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
"runtime\python.exe" -X utf8 "start.py" --autostart off
pause
