@echo off
setlocal
cd /d "%~dp0"

echo [1/5] Checking Python...
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found in PATH.
  pause
  exit /b 1
)

echo [2/5] Installing dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 goto :error
if exist "requirements-voice.txt" (
  python -m pip install -r requirements-voice.txt
  if errorlevel 1 echo [warn] voice dependencies not installed - continuing without voice.
)

echo [3/5] Preparing workspace...
if not exist "capri_workspace" mkdir "capri_workspace"
if not exist "assets\voice\vosk-model-small-ru-0.22" (
  echo [warn] Voice model not found. Run: python tools\setup_voice.py
)

echo [4/5] Checking voice support...
set "VOICE="
python -c "import vosk" >nul 2>nul
if not errorlevel 1 set "VOICE=--collect-all vosk"
if not defined VOICE echo [warn] vosk not installed - voice commands will be unavailable.

echo [5/5] Building with PyInstaller...
set "ICON="
if exist "assets\capri.ico" set "ICON=--icon assets\capri.ico"

python -m PyInstaller --noconfirm --clean --windowed --name Capri ^
  %ICON% ^
  %VOICE% ^
  --add-data "assets;assets" ^
  --add-data "capri_workspace;capri_workspace" ^
  main.py
if errorlevel 1 goto :error

echo.
echo Build done: dist\Capri\Capri.exe
pause
exit /b 0

:error
echo.
echo Build failed. See the output above.
pause
exit /b 1
