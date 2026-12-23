@echo off
rem RimLink capture for Windows testers. Needs Python 3.12+ (python.org), best 3.14.
rem The first start downloads the libraries it needs into .venv next to this file.
rem For USB bytes: install USBPcap, reboot, then right-click this file, "Run as administrator".
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
set VPY=.venv\Scripts\python.exe
if not exist %VPY% %PY% -m venv .venv
rem install only when something is missing, so later starts work offline
%VPY% -c "import rimlink, dpkt, paho.mqtt.client, rich, yaml" 2>nul || %VPY% -m pip install --quiet --disable-pip-version-check -e . || goto failed
%VPY% -m rimlink capture --out captures %*
pause
exit /b
:failed
echo Setup failed. The first start needs Python 3.12 or newer and an internet connection.
echo If you installed a newer Python just now, delete the .venv folder and start again.
pause
exit /b 1
