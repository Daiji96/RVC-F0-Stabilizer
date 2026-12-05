@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "APP_FILE=rvc_f0_stabilizer_gui.py"
set "REQ_FILE=requirements.txt"
set "VENV_DIR=.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

echo ==================================================
echo  RVC F0 Stabilizer Launcher
echo ==================================================
echo.

if not exist "%APP_FILE%" (
  echo [ERROR] %APP_FILE% was not found.
  echo         Put this .bat file next to the application file.
  pause
  exit /b 1
)

if not exist "%REQ_FILE%" (
  echo [ERROR] %REQ_FILE% was not found.
  pause
  exit /b 1
)

rem ----- Find Python -----
set "PY_CMD=python"
where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python was not found.
    echo         Install Python 3.9 or newer and add it to PATH.
    pause
    exit /b 1
  )
  set "PY_CMD=py -3"
)

rem ----- Create local virtual environment on first run -----
if not exist "%VENV_PY%" (
  echo [INFO] Creating local virtual environment...
  %PY_CMD% -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
  )
)

rem ----- Install only what is missing / outdated -----
echo [INFO] Checking dependencies...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ_FILE%"
if errorlevel 1 (
  echo [ERROR] Dependency installation failed.
  pause
  exit /b 1
)

echo [INFO] Starting the application...
"%VENV_PY%" "%APP_FILE%"
if errorlevel 1 (
  echo [ERROR] The application exited with an error.
  pause
)
