@echo off
setlocal
cd /d "%~dp0"

if not exist "dist\\Hasapla.exe" (
  echo ERROR: Hasapla.exe is missing.
  echo Download the Windows Hasapla build or build it on a development PC first.
  pause
  exit /b 1
)

echo Starting the Hasapla server. Python is not required.
start "" "%~dp0dist\\Hasapla.exe"
