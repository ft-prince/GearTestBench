@echo off
rem Installs Gear Test Monitoring as a Windows service with NSSM (https://nssm.cc):
rem starts at boot without anyone logging in, and restarts by itself if it ever stops.
rem   1. Run start_bench.bat once first (sets up .venv and bench_config.bat with the passwords).
rem   2. Put nssm.exe (win64 folder of the NSSM zip) in this folder, or on PATH.
rem   3. Right-click this file > Run as administrator.
rem   install_service.bat --remove   uninstalls the service.
setlocal
cd /d "%~dp0"
set SVC=GearTestBench

net session >nul 2>&1 || goto :needadmin

set NSSM=
if exist "%CD%\nssm.exe" set NSSM="%CD%\nssm.exe"
if not defined NSSM where nssm >nul 2>&1 && set NSSM=nssm
if not defined NSSM goto :nonssm

if /i "%~1"=="--remove" goto :remove

if not exist ".venv\Scripts\python.exe" goto :needsetup
if not exist "bench_config.bat" goto :needsetup
call bench_config.bat
findstr /c:"change-me" bench_config.bat >nul && goto :needsetup

rem start_bench.bat --autostart would start a second copy on the same port
schtasks /delete /tn "Renata Gear Test Monitoring" /f >nul 2>&1

%NSSM% stop %SVC% >nul 2>&1
%NSSM% remove %SVC% confirm >nul 2>&1
if not exist logs mkdir logs

%NSSM% install %SVC% "%CD%\.venv\Scripts\python.exe" app.py || goto :fail
%NSSM% set %SVC% AppDirectory "%CD%"
%NSSM% set %SVC% DisplayName "Renata Gear Test Monitoring"
%NSSM% set %SVC% Description "Live OK/NOK judging of MMARTE gearbox bench-test logs"
%NSSM% set %SVC% Start SERVICE_AUTO_START
%NSSM% set %SVC% AppEnvironmentExtra "SUPERVISOR_PASSWORD=%SUPERVISOR_PASSWORD%" "ADMIN_PASSWORD=%ADMIN_PASSWORD%" "SECRET_KEY=%SECRET_KEY%" "HOST=%HOST%" "PORT=%PORT%"
%NSSM% set %SVC% AppStdout "%CD%\logs\server.log"
%NSSM% set %SVC% AppStderr "%CD%\logs\server.log"
%NSSM% set %SVC% AppRotateFiles 1
%NSSM% set %SVC% AppRotateBytes 10485760
%NSSM% set %SVC% AppExit Default Restart
%NSSM% set %SVC% AppRestartDelay 5000
%NSSM% start %SVC% || goto :fail

rem open the dashboard in the browser whenever this Windows user logs in
(
  echo [InternetShortcut]
  echo URL=http://127.0.0.1:%PORT%/
) > "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Gear Test Dashboard.url"

echo.
echo Service %SVC% installed and running: http://127.0.0.1:%PORT%/
echo Server log: %CD%\logs\server.log
echo The dashboard opens in the browser at every logon.
echo After changing bench_config.bat, run this file again.
pause
exit /b 0

:remove
%NSSM% stop %SVC% >nul 2>&1
%NSSM% remove %SVC% confirm
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Gear Test Dashboard.url" >nul 2>&1
echo Service removed.
pause
exit /b 0

:needadmin
echo Right-click install_service.bat and choose "Run as administrator".
pause
exit /b 1
:nonssm
echo nssm.exe not found. Download NSSM from https://nssm.cc/download, and copy win64\nssm.exe into %CD%
pause
exit /b 1
:needsetup
echo Run start_bench.bat first and set real passwords in bench_config.bat, then run this again.
pause
exit /b 1
:fail
echo Installing the service failed. See the messages above.
pause
exit /b 1
