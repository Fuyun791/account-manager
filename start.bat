@echo off
rem === Request admin privileges ===
rem OneDragon-Launcher.exe self-elevates via UAC only when its parent is NOT admin.
rem From a non-elevated background service that ShellExecuteEx fails (error 5) and
rem the game never starts. Running this service as admin makes the launcher inherit
rem the admin token and skip its own elevation, so the game launches normally.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting administrator privileges...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
set "PYW=.venv\Scripts\pythonw.exe"
set "PROBE=_venv_probe.tmp"
set "BASEPY="

rem === Step 1: try common PATH commands ===
call :try_cmd "py -3"
if defined BASEPY goto :check_venv
call :try_cmd "python3"
if defined BASEPY goto :check_venv
call :try_cmd "python"
if defined BASEPY goto :check_venv

rem === Step 2: search known install roots (conda / python.org / WorkBuddy) ===
for %%R in (
  "%USERPROFILE%\anaconda3"
  "%USERPROFILE%\miniconda3"
  "%USERPROFILE%\miniforge3"
  "%USERPROFILE%\mambaforge"
  "%USERPROFILE%\AppData\Local\Continuum\anaconda3"
  "%USERPROFILE%\AppData\Local\Programs\Python\Python313"
  "%USERPROFILE%\AppData\Local\Programs\Python\Python312"
  "%USERPROFILE%\AppData\Local\Programs\Python\Python311"
  "C:\ProgramData\anaconda3"
  "C:\ProgramData\miniconda3"
  "C:\ProgramData\miniforge3"
  "C:\Program Files\Python313"
  "C:\Program Files\Python312"
  "C:\hero\OneDragon\ZZZ-OD\.venv\Scripts"
) do (
  if exist "%%~R\python.exe" call :try_path "%%~R\python.exe"
  if defined BASEPY goto :check_venv
)

rem wildcard for conda-like folders under user profile and ProgramData
for /d %%D in ("%USERPROFILE%\*conda*" "%USERPROFILE%\*forge*" "C:\ProgramData\*conda*" "C:\ProgramData\*forge*") do (
  if exist "%%~D\python.exe" call :try_path "%%~D\python.exe"
  if defined BASEPY goto :check_venv
)

rem WorkBuddy bundled python versions (version folder may differ)
for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do (
  if exist "%%~D\python.exe" call :try_path "%%~D\python.exe"
  if defined BASEPY goto :check_venv
)

rem === Step 2b: let PowerShell search every drive for conda-style installs ===
for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-PSDrive -PSProvider FileSystem | ForEach-Object { Get-ChildItem -Path ($_.Root + '*conda*'), ($_.Root + '*forge*') -Directory -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName 'python.exe' } } | Where-Object { Test-Path $_ }"') do (
  call :try_path "%%P"
  if defined BASEPY goto :check_venv
)

rem === Step 2c: python.org and WorkBuddy runtime folders ===
for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-ChildItem -Path ($env:LOCALAPPDATA + '\Programs\Python'), ($env:USERPROFILE + '\.workbuddy\binaries\python\versions') -Filter python.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 5 -ExpandProperty FullName"') do (
  call :try_path "%%P"
  if defined BASEPY goto :check_venv
)

if not defined BASEPY goto :no_python
goto :check_venv

:try_cmd
set "CAND=%~1"
%CAND% -c "print(chr(79)+chr(75))" > "%PROBE%" 2>nul
set "TOK="
set /p TOK=<"%PROBE%" 2>nul
if "%TOK%"=="OK" set BASEPY=%CAND%
del "%PROBE%" >nul 2>&1
exit /b

:try_path
set "CAND=%~1"
"%CAND%" -c "print(chr(79)+chr(75))" > "%PROBE%" 2>nul
set "TOK="
set /p TOK=<"%PROBE%" 2>nul
if "%TOK%"=="OK" set BASEPY="%CAND%"
del "%PROBE%" >nul 2>&1
exit /b

:no_python
echo [ERROR] No usable Python found.
echo Searched PATH commands, conda roots, python.org folders and WorkBuddy runtime.
echo Install Python 3 or put python.exe on PATH, then run start.bat again.
pause
exit /b 1

:check_venv
rem === Step 3: verify the bundled .venv really RUNS here ===
set "VENV_OK=0"
if not exist "%PY%" goto :rebuild
"%PY%" -c "print(chr(79)+chr(75))" > "%PROBE%" 2>nul
set "TOK="
set /p TOK=<"%PROBE%" 2>nul
if "%TOK%"=="OK" set "VENV_OK=1"
del "%PROBE%" >nul 2>&1
if "%VENV_OK%"=="1" goto :start

:rebuild
rem === Step 4: rebuild venv with the detected Python ===
echo [setup] Virtual env missing or incompatible, rebuilding with %BASEPY% ...
if exist ".venv" rmdir /s /q .venv
call %BASEPY% -m venv .venv
if errorlevel 1 goto :venv_fail
set "VENV_OK=0"
"%PY%" -c "print(chr(79)+chr(75))" > "%PROBE%" 2>nul
set "TOK="
set /p TOK=<"%PROBE%" 2>nul
if "%TOK%"=="OK" set "VENV_OK=1"
del "%PROBE%" >nul 2>&1
if "%VENV_OK%"=="0" goto :venv_fail
goto :start

:venv_fail
echo [ERROR] Failed to create a working virtual environment.
pause
exit /b 1

:start
start "account-manager" /MIN "%PYW%" "%~dp0app.py"
echo Service started in background. Open http://127.0.0.1:8777
echo To stop: run stop.bat
