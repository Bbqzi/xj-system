@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
start "" "runtime\pythonw.exe" -X utf8 "start.py" --background
exit /b 0
