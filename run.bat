@echo off
title PC Screen for Phone
cd /d "%~dp0"
if not exist venv-audio\Scripts\python.exe (
  echo Pehle setup.bat chalayen.
  pause
  exit /b
)
if exist venv-audio\Scripts\pythonw.exe (
  start "" "venv-audio\Scripts\pythonw.exe" tray.py
) else (
  start "" /min venv-audio\Scripts\python.exe pc_screen.py
)
timeout /t 2 >nul
exit /b
