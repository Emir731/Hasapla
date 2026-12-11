@echo off
setlocal
cd /d "%~dp0"

if not exist "%~dp0Hasapla.exe" (
  echo ERROR: Hasapla.exe is missing.
  echo Extract the Hasapla-Windows package so Hasapla.exe is beside this file.
  pause
  exit /b 1
)

set HASAPLA_KIOSK=1
echo Starting the Hasapla server. Python is not required.
start "" "%~dp0Hasapla.exe"
