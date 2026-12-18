@echo off
setlocal
title Digital Dropkick FieldStation - close to stop
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0Watch-Windows.ps1"
if errorlevel 1 (
  echo Watcher stopped or blocked. Keep security policy enabled. Use OPEN-TOOLS.html manually.
  pause
)
endlocal
