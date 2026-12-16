@echo off
rem Double-click to install CS Powerhouse Site Ops, or to upgrade an install you already have.
rem It checks for Python, offers to install it, then sets everything up and opens the dashboard.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
set "setup_exit=%errorlevel%"
if not "%setup_exit%"=="0" (
    echo.
    echo Setup did not finish. Nothing that was already installed was removed.
    pause
)
exit /b %setup_exit%
