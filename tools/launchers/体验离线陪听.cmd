@echo off
setlocal
cd /d "%~dp0..\..\src" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH="
if exist "..\.venv\Scripts\python.exe" (
  "..\.venv\Scripts\python.exe" -B -S -m qqm_agent.companion --demo
) else (
  where py >nul 2>nul
  if errorlevel 1 (
    python -B -S -m qqm_agent.companion --demo
  ) else (
    py -3 -B -S -m qqm_agent.companion --demo
  )
)
if errorlevel 1 (
  echo The offline demo needs Python 3.12 or newer and a local browser.
  pause
  exit /b 1
)
