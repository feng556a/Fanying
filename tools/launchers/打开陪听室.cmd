@echo off
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo Please install qqmusic-agent in .venv first.
  pause
  exit /b 1
)
chcp 65001 >nul
start "" ".venv\Scripts\pythonw.exe" -m qqm_agent.companion
