@echo off
rem === Request admin privileges ===
rem The service runs as admin, so stopping it also needs an elevated process.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting administrator privileges...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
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
