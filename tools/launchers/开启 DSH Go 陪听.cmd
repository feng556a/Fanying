@echo off
setlocal
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\python.exe" (
  echo Install qqmusic-agent in .venv first.
  pause
  exit /b 1
)
if not exist ".cache\go-dock\bin\Fanying.Go.exe" (
  powershell.exe -NoProfile -File "adapters\dsh-go\build.ps1"
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $go=Join-Path $env:LOCALAPPDATA 'Programs\DSH Go\dsh_go.exe'; $active=Get-Process -Name dsh_go -ErrorAction Ignore | Select-Object -First 1; if ($active) { $go=$active.Path }; if (!$active -or $active.MainWindowHandle -eq [IntPtr]::Zero) { Start-Process -FilePath $go -WorkingDirectory (Split-Path $go) }; Start-Process -FilePath (Resolve-Path '.cache\go-dock\bin\Fanying.Go.exe').Path"
if errorlevel 1 pause
