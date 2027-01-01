@echo off
setlocal
cd /d "%~dp0"

REM Keep the desktop launcher unchanged; this entry point is for development.
if not defined MPV_HOME set "MPV_HOME=C:\tools\libmpv"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0watch_desktop.ps1"
endlocal
