@echo off
setlocal
cd /d "%~dp0..\.."
if exist ".cache\go-dock\bin\Fanying.Go.exe" start "" /wait ".cache\go-dock\bin\Fanying.Go.exe" --stop
