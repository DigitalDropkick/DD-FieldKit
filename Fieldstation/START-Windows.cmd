@echo off
setlocal DisableDelayedExpansion
title Digital Dropkick Fieldstation
set "FS_KIT=%~dp0"
for %%I in ("%FS_KIT%..") do set "FS_DRIVE=%%~fI"
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "PYLAUNCHER_DRYRUN="
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
set "FS_PY_ARGS="
if exist "%FS_KIT%runtime\windows-x86_64\python\python.exe" (
  set "FS_PYTHON=%FS_KIT%runtime\windows-x86_64\python\python.exe"
  goto verify
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 (
  set "FS_PYTHON=py"
  set "FS_PY_ARGS=-3"
  goto launch
)
for /f "delims=" %%P in ('where python.exe 2^>nul') do if /I not "%%~dpP"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" (
  set "FS_PYTHON=%%P"
  goto verify
)
goto missing
:verify
"%FS_PYTHON%" -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 goto missing
:launch
"%FS_PYTHON%" %FS_PY_ARGS% "%FS_KIT%app\fieldstation.py" --drive "%FS_DRIVE%" %*
set "FS_RESULT=%ERRORLEVEL%"
if not "%FS_RESULT%"=="0" (
  echo.
  echo Fieldstation did not start. Read the error above and README-Windows.md.
  pause
)
exit /b %FS_RESULT%
:missing
echo Fieldstation needs Python 3.10 or newer. No software has been installed.
echo See README-Windows.md for installed or portable runtime setup.
echo Python: https://www.python.org/downloads/windows/
echo QEMU: https://www.qemu.org/download/#windows
powershell.exe -NoProfile -NonInteractive -Command "Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.MessageBox]::Show('This launcher needs Python 3.10 or newer and a compatible QEMU runtime. No software was installed. See README-Windows.md in the Fieldstation folder. Python: https://www.python.org/downloads/windows/   QEMU: https://www.qemu.org/download/#windows','Fieldstation - runtime setup needed','OK','Information')" >nul 2>nul
pause
exit /b 2
