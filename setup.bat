@echo off
title Phone Screen setup
cd /d "%~dp0"
echo === Pehli baar setup: venv + packages ===
if not exist venv-audio (
  python -m venv venv-audio
)
venv-audio\Scripts\python.exe -m pip install --upgrade pip
venv-audio\Scripts\python.exe -m pip install -r requirements.txt
echo.
echo Tayyar. Ab run.bat chalayen.
pause
