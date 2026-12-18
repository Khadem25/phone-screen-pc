@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   PC Screen on Phone - شروع ہو رہا ہے
echo ============================================
set PY=
rem ==== پاس ورڈ یہاں بدلیں (اپنا مضبوط پاس ورڈ رکھیں) ====
set PCSCREEN_PASSWORD=1234
where python >nul 2>nul && set PY=python
if "%PY%"=="" (
  if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe
)
if "%PY%"=="" (
  echo Python نہیں ملا۔ پہلے Python 3 انسٹال کریں: https://www.python.org/downloads/
  pause
  exit /b
)
echo ضروری حصے چیک ہو رہے ہیں (پہلی بار انٹرنیٹ چاہیے)...
%PY% -c "import pycaw" 2>nul || %PY% -m pip install --quiet comtypes pycaw
echo سرور شروع ہو رہا ہے...
if exist "venv-audio\Scripts\pythonw.exe" (
  venv-audio\Scripts\python.exe -c "import pystray, PIL" 2>nul || venv-audio\Scripts\python.exe -m pip install --quiet pystray pillow
  start "" "venv-audio\Scripts\pythonw.exe" tray.py
) else (
  start "" /min %PY% pc_screen.py
)
timeout /t 4 >nul
echo.
echo اب فون یا دوسرے کمپیوٹر کے براؤزر میں یہ لنک کھولیں:
echo   اسی نیٹ ورک پر:  http://%COMPUTERNAME%:8089/
%PY% -c "import subprocess,re;o=subprocess.run(['ipconfig'],capture_output=True,text=True).stdout;import sys;[print('   Tailscale IP:   http://'+m+':8089/') for m in re.findall(r'100\.\d+\.\d+\.\d+',o)]" 2>nul
echo   پاس ورڈ: 1234  (pc_screen.py میں PASSWORD سے تبدیل کریں)
echo.
pause
