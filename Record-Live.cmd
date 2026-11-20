@echo off
cd /d "%~dp0"
set SECONDS=%~1
if "%SECONDS%"=="" set SECONDS=30
echo Start review.py first, then open the /live page it serves (workspace top bar:
echo "Live view") and KEEP IT OPEN during this recording — captions pump only while
echo the page is open; a page opened after recording just seeds one static clip.
echo Recording %SECONDS% s from the default microphone; levels stream live, and
echo 4 s segments are uploaded as they finish so captions roll in while you talk
echo (4 s is the shortest chunk this PC's Whisper can keep up with on real speech).
echo Start talking when the REC chip appears on the live page.
echo Tip: talk close to the mic (10 cm); pass a second arg for seconds (default 30).
".venv\Scripts\python.exe" device.py record --seconds %SECONDS% --live --chunk 4 --endpoint http://127.0.0.1:8787 --token-file laptop-state\device.token
pause
