@echo off
set "FOUND="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8777" ^| findstr "LISTENING"') do set "FOUND=%%a"
if "%FOUND%"=="" (
  echo No service listening on port 8777.
  pause
  exit /b
)
echo Stopping account manager, PID=%FOUND%
taskkill /PID %FOUND% /F
echo Stopped.
