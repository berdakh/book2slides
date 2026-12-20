@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-windows.ps1" %*
set rc=%ERRORLEVEL%
if not "%rc%"=="0" (
  echo.
  echo Installation is incomplete. See the log path printed above.
  pause
)
exit /b %rc%
