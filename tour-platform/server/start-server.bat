@echo off
rem Starts the Mantis Tours server on the office computer.
rem Data is kept in the MantisData folder in your user folder. Change DATA below to move it.
rem NOT TESTED on Windows yet: written on Linux. See README.md.
setlocal
set DATA=%USERPROFILE%\MantisData
cd /d "%~dp0"
python -m mantis_server serve --data "%DATA%" --host 0.0.0.0 --port 8080
pause
