@echo off
setlocal
cd /d "%~dp0"
if not exist "dist\VideoTrimmerCompressor\VideoTrimmerCompressor.exe" echo Run build_exe.cmd first. & goto :error
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not defined ISCC echo Inno Setup not found. Install it, or set ISCC to the full path of ISCC.exe. & goto :error
"%ISCC%" installer.iss || goto :error
echo Installer created: dist\installer\VideoTrimmerCompressor-Setup.exe
pause
exit /b 0
:error
pause
exit /b 1
