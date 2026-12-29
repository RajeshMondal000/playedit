@echo off
setlocal
cd /d "%~dp0"
if not exist "dist\PlayEdit\PlayEdit.exe" echo Run build_exe.cmd first. & goto :error
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not defined ISCC echo Inno Setup not found. Install it, or set ISCC to the full path of ISCC.exe. & goto :error
rem One version source: desktop_app\__init__.py
for /f tokens^=2^ delims^=^" %%v in ('findstr /b "__version__" desktop_app\__init__.py') do set "APP_VERSION=%%v"
if not defined APP_VERSION echo Version not found. & goto :error
"%ISCC%" /DAppVersion=%APP_VERSION% installer.iss || goto :error
echo Installer created: dist\installer\PlayEdit-Setup.exe
pause
exit /b 0
:error
pause
exit /b 1
