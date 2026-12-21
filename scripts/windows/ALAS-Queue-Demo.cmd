@echo off
setlocal
pushd "%~dp0..\.."
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "webui\dist\index.html" goto setup
".venv\Scripts\python.exe" scripts\python\run_alas_webui.py --queue-demo --port 25552 --open
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" pause
exit /b %rc%
:setup
echo Install the console dependencies and build the WebUI first.
echo See docs\operator-agent.zh-CN.md
popd
pause
exit /b 1
