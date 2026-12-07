@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Python 3.11 or newer is required. Install it from https://www.python.org/
    pause
    exit /b 1
  )
  echo First-time setup: creating the Hasapla environment...
  py -3 -m venv .venv
  if errorlevel 1 goto :error
  call ".venv\Scripts\activate.bat"
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
  if errorlevel 1 goto :error
) else (
  call ".venv\Scripts\activate.bat"
)

echo.
echo Starting Hasapla. Keep this window open while the store uses the app.
python app.py
goto :eof

:error
echo.
echo Hasapla could not start. Check the error above.
pause
exit /b 1
