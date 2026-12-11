@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer is required.
  pause
  exit /b 1
)
if not exist wheelhouse mkdir wheelhouse
echo Downloading Windows Python wheels for offline installation...
py -3 -m pip download --only-binary=:all: --dest wheelhouse -r requirements.txt
if errorlevel 1 goto :error
echo.
echo Offline packages are ready in the wheelhouse folder.
echo Copy the full Hasapla folder and wheelhouse to the market PC.
pause
exit /b 0
:error
echo Package download failed. Check Python version and internet access.
pause
exit /b 1
