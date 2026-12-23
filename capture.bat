@echo off
rem RimLink capture for Windows testers. Needs Python 3.12+ (python.org), best 3.14.
rem The first start downloads the libraries it needs into .venv next to this file.
rem For USB bytes: install USBPcap, reboot, then right-click this file, "Run as administrator".
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
set VPY=.venv\Scripts\python.exe
echo Starting RimLink capture ...
rem everything is there already: later starts skip the setup and work offline
%VPY% -c "import rimlink, dpkt, paho.mqtt.client, rich, yaml" >nul 2>nul && goto run
echo.
echo First start: setting things up. This happens only once and can take a few minutes.
echo Please leave this window open, even when nothing moves for a while.
echo.
echo Step 1 of 2: preparing a private Python folder, .venv ...
if not exist %VPY% %PY% -m venv .venv || goto failed
echo Step 2 of 2: downloading and installing the libraries ...
%VPY% -m pip install --disable-pip-version-check -e . || goto failed
echo.
echo Setup done.
:run
%VPY% -m rimlink capture --out captures %*
pause
exit /b
:failed
echo.
echo Setup failed. The first start needs Python 3.12 or newer and an internet connection.
echo If you installed a newer Python just now, delete the .venv folder and start again.
pause
exit /b 1
