@echo off
setlocal
cd /d "%~dp0"

rem Capri is built from Capri.spec.
rem   build.bat        full build with voice commands  -> dist\Capri\       (~210 MB)
rem   build.bat lite   no voice, for a flash drive    -> dist\Capri-lite\ (~70 MB)

set "MODE=%~1"
if "%MODE%"=="" set "MODE=full"
if /i "%MODE%"=="lite" goto :mode_ok
if /i "%MODE%"=="full" goto :mode_ok
echo Unknown argument "%MODE%". Use "lite" or "full".
exit /b 1
:mode_ok

echo [1/4] Checking Python...
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found in PATH.
  pause
  exit /b 1
)

echo [2/4] Installing dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 goto :error

set "CAPRI_VOICE="
if /i "%MODE%"=="full" call :check_voice

set "CAPRI_ICON="
if exist "assets\capri.ico" set "CAPRI_ICON=%CD%\assets\capri.ico"

if defined CAPRI_VOICE (
  set "NAME=Capri"
) else (
  set "NAME=Capri-lite"
)

echo [3/4] Building %NAME% with PyInstaller...
python -m PyInstaller --noconfirm --clean Capri.spec
if errorlevel 1 goto :error

echo [4/4] Checking the build...
rem The build is a windowed app: cmd does not wait for it by itself, hence start /wait.
start /wait "" "dist\%NAME%\Capri.exe" --selfcheck "%TEMP%\capri_selfcheck.json"
if errorlevel 1 (
  echo.
  echo Build finished, but SELFCHECK FAILED. Report: %TEMP%\capri_selfcheck.json
  goto :error
)

echo.
echo Build done: dist\%NAME%\Capri.exe
echo Selfcheck passed. Report: %TEMP%\capri_selfcheck.json
pause
exit /b 0

:check_voice
rem The full build needs vosk and the model; otherwise build lite honestly.
python -c "import vosk" >nul 2>nul
if errorlevel 1 (
  echo [warn] vosk is not installed: pip install -r requirements-voice.txt
  echo        Building LITE instead - without voice commands.
  exit /b 0
)
python -m pip install -r requirements-voice.txt
if errorlevel 1 (
  echo [warn] Voice dependencies did not install.
  echo        Building LITE instead - without voice commands.
  exit /b 0
)
if not exist "assets\voice\vosk-model-small-ru-0.22" (
  echo [warn] Voice model not found. Run: python tools\setup_voice.py
  echo        Building LITE instead - without voice commands.
  exit /b 0
)
set "CAPRI_VOICE=1"
exit /b 0

:error
echo.
echo Build failed. See the output above.
pause
exit /b 1
