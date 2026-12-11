@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Python 3.11 or newer is required. Install Python before going offline.
    pause
    exit /b 1
  )
  if not exist "wheelhouse" (
    echo ERROR: Offline packages are missing.
    echo Run prepare_offline_packages.bat on a Windows PC with internet.
    echo Copy the wheelhouse folder here before disconnecting the internet.
    pause
    exit /b 1
  )
  echo Creating the local Hasapla environment...
  py -3 -m venv .venv
  if errorlevel 1 goto :error
)

call ".venv\Scripts\activate.bat"
python -c "import flask, waitress" >nul 2>nul
if errorlevel 1 (
  if not exist "wheelhouse" (
    echo ERROR: Required packages are not installed and no offline wheelhouse exists.
    pause
    exit /b 1
  )
  echo Installing Hasapla from local offline packages...
  python -m pip install --no-index --find-links=wheelhouse -r requirements.txt
  if errorlevel 1 goto :error
)

set HASAPLA_KIOSK=1
echo.
echo Starting Hasapla locally in full-screen kiosk mode.
echo Internet is not required. Keep this window open during store hours.
python app.py
goto :eof

:error
echo.
echo Hasapla could not start. Check the error above.
pause
exit /b 1
