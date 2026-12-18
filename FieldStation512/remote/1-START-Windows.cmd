@echo off
setlocal
set "FS_ARCH=amd64"
if /I "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "FS_ARCH=arm64"
if /I "%PROCESSOR_ARCHITEW6432%"=="ARM64" set "FS_ARCH=arm64"
if /I "%PROCESSOR_ARCHITECTURE%"=="x86" if "%PROCESSOR_ARCHITEW6432%"=="" goto tools
start "" "%~dp0Tools\WiFi\windows-%FS_ARCH%.exe"
if not errorlevel 1 exit /b 0
:tools
start "" "%~dp0OPEN-TOOLS.html"
