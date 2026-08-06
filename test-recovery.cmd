@echo off
setlocal
set "APP_DIR=%~dp0"
py -3 --version >nul 2>&1
if not errorlevel 1 (
  py -3 "%APP_DIR%uestc_autologin.py" test-recovery --timeout 180 --poll-seconds 10
) else (
  python "%APP_DIR%uestc_autologin.py" test-recovery --timeout 180 --poll-seconds 10
)
set "EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EXIT_CODE%
