@echo off
rem Source checkout installer for development. The release uses PrivacyGuard-Setup.exe.
powershell.exe -NoProfile -File "%~dp0installer\install.ps1" %*
set RESULT=%ERRORLEVEL%
echo.
pause
exit /b %RESULT%
