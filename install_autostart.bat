@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'; $shell = New-Object -ComObject WScript.Shell; $shortcut = $shell.CreateShortcut((Join-Path $startup 'Hasapla.lnk')); $shortcut.TargetPath = $env:ComSpec; $shortcut.Arguments = '/c ""' + (Join-Path (Get-Location) 'start_hasapla.bat') + '""'; $shortcut.WorkingDirectory = (Get-Location).Path; $shortcut.WindowStyle = 7; $shortcut.Save()"
if errorlevel 1 (
  echo Could not create the Windows startup shortcut.
  pause
  exit /b 1
)
echo Hasapla will now start automatically when this Windows account signs in.
echo Keep the Hasapla folder in its current location.
pause
