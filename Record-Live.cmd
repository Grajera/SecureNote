@echo off
cd /d "%~dp0"
set SECONDS=%~1
if "%SECONDS%"=="" set SECONDS=30
echo Recording %SECONDS% s from the default microphone.
echo Start Start-Receiver.cmd in another window first.
".venv\Scripts\python.exe" device.py record --seconds %SECONDS%
if errorlevel 1 goto done
".venv\Scripts\python.exe" device.py send --token-file laptop-state\device.token
:done
pause
