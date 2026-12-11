@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 goto :error
)
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
if errorlevel 1 goto :error
pyinstaller --noconfirm --clean --onefile --name Hasapla --add-data "templates;templates" --add-data "static;static" app.py
if errorlevel 1 goto :error
echo.
echo Build complete: dist\Hasapla.exe
pause
goto :eof
:error
echo Build failed. Check the error above.
pause
exit /b 1
