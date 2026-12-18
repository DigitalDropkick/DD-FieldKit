@echo off
setlocal
title Digital Dropkick - Refresh my tools
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0Refresh-Windows.ps1"
if errorlevel 1 echo Unable to update. Keep security settings enabled and use Refresh.html instead.
pause
endlocal
