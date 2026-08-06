@echo off
setlocal
set "APP_DIR=%~dp0"
py -3 --version >nul 2>&1
if not errorlevel 1 (
  py -3 "%APP_DIR%uestc_autologin.py" setup --scope user
) else (
  python "%APP_DIR%uestc_autologin.py" setup --scope user
)
set "EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EXIT_CODE%
