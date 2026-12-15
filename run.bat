@echo off
title PC Screen for Phone
cd /d "%~dp0"
if not exist venv-audio\Scripts\python.exe (
  echo Pehle setup.bat chalayen.
  pause
  exit /b
)
echo Server: http://127.0.0.1:8089/  aur https://<tailscale-ip>:8443/
venv-audio\Scripts\python.exe pc_screen.py
pause
