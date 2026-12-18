@echo off
setlocal
title Digital Dropkick - Incident desk
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0Sweep.ps1"
if errorlevel 1 echo Collection stopped. Check permissions and script policy. Keep any partial output.
pause
