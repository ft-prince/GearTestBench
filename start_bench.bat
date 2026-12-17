@echo off
rem Gear Test Monitoring - one-click start on the Windows bench PC.
rem   First run : creates .venv, installs requirements, writes bench_config.bat (passwords) and stops so you can edit it.
rem   Every run : starts the server and opens the dashboard in the browser.
rem   start_bench.bat --autostart   also starts it by itself every time this Windows user logs in.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Setting up Python environment ^(needs Python 3.10+ and internet once^)...
  py -3 -m venv .venv || python -m venv .venv || goto :nopython
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :fail
)

if exist "bench_config.bat" goto :configured
rem Not inside ( ) on purpose: cmd expands %KEY% in a block before the line that sets it runs.
rem no quote at the start: cmd /c strips the first and last quote of a line that starts with one
for /f %%k in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"') do set KEY=%%k
> bench_config.bat echo rem Gear Test Monitoring settings. Change both passwords, then run start_bench.bat again.
>> bench_config.bat echo set SUPERVISOR_PASSWORD=change-me-supervisor
>> bench_config.bat echo set ADMIN_PASSWORD=change-me-admin
>> bench_config.bat echo set SECRET_KEY=%KEY%
>> bench_config.bat echo rem 127.0.0.1 = this PC only. 0.0.0.0 = also other PCs on the shop-floor network.
>> bench_config.bat echo set HOST=127.0.0.1
>> bench_config.bat echo set PORT=8000
echo.
echo Created bench_config.bat. Open it, set the supervisor and admin passwords, then run start_bench.bat again.
notepad bench_config.bat
exit /b 0

:configured
call bench_config.bat
findstr /c:"change-me" bench_config.bat >nul && (
  echo Set real passwords in bench_config.bat first.
  notepad bench_config.bat
  exit /b 1
)

if /i "%~1"=="--autostart" (
  schtasks /create /tn "Renata Gear Test Monitoring" /tr "\"%~f0\"" /sc onlogon /f >nul && echo Autostart at logon installed.
)

rem open the browser a few seconds later, once the server is listening
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:%PORT%"
echo Gear Test Monitoring running on port %PORT%. Close this window to stop it.
".venv\Scripts\python.exe" app.py
exit /b %errorlevel%

:nopython
echo Python 3 was not found. Install it from python.org ^(tick "Add to PATH"^), then run this again.
pause
exit /b 1
:fail
echo Installing the requirements failed. Check the internet connection and run this again.
pause
exit /b 1
