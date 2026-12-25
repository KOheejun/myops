@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not defined CAREER_SCOUT_DIR set "CAREER_SCOUT_DIR=%USERPROFILE%\Documents\ChatGPT\Career Scout"
set "PY=%CAREER_SCOUT_DIR%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -m myops.app serve --live --every 1440
pause
