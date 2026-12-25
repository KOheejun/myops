@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not defined CAREER_SCOUT_DIR set "CAREER_SCOUT_DIR=%USERPROFILE%\Documents\ChatGPT\Career Scout"
set "PY=%CAREER_SCOUT_DIR%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLL%" winget install -e --id Ollama.Ollama --source winget
if exist "%OLL%" "%OLL%" pull qwen2.5:7b
"%PY%" -m myops.trial
echo DONE
pause
