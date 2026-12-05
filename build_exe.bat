@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "APP_FILE=rvc_f0_stabilizer_gui.py"
set "REQ_FILE=requirements.txt"
set "VENV_DIR=.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "EXE_NAME=RVC_F0_Stabilizer"
set "DIST_DIR=dist"
set "BUILD_DIR=build"

echo ==================================================
echo  RVC F0 Stabilizer - EXE builder
echo ==================================================
echo.

if not exist "%APP_FILE%" (
  echo [ERROR] %APP_FILE% was not found.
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

if not exist "%VENV_PY%" (
  echo [INFO] Creating local virtual environment...
  %PY_CMD% -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
  )
)

echo [INFO] Installing dependencies and PyInstaller...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ_FILE%" pyinstaller
if errorlevel 1 (
  echo [ERROR] Dependency installation failed.
  pause
  exit /b 1
)

echo [INFO] Removing numba cache files before packaging...
for /r "%VENV_DIR%\Lib\site-packages" %%f in (*.nbc *.nbi) do del /q "%%f" 2>nul

echo [INFO] Building the executable...
"%VENV_PY%" -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --onedir ^
  --windowed ^
  --name "%EXE_NAME%" ^
  --collect-all librosa ^
  --collect-all sounddevice ^
  --hidden-import=scipy.signal ^
  "%APP_FILE%"
if errorlevel 1 (
  echo [ERROR] Build failed. See the log above.
  pause
  exit /b 1
)

echo.
echo [OK] Build completed.
echo.
echo Executable:
echo   %CD%\%DIST_DIR%\%EXE_NAME%\%EXE_NAME%.exe
echo.
echo Keep the whole "%DIST_DIR%\%EXE_NAME%" folder together.
echo.
pause
