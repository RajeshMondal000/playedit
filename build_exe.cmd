@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv-desktop\Scripts\python.exe" py -3.13 -m venv .venv-desktop || goto :error
.venv-desktop\Scripts\python.exe -m pip install --require-hashes -r desktop_requirements.lock || goto :error
.venv-desktop\Scripts\python.exe build.py || goto :error
pause
exit /b 0
:error
pause
exit /b 1
