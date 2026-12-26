@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "py=.venv\Scripts\python.exe"
set "PATH=%CD%\.venv\Scripts;%PATH%"
if not exist "%py%" goto setup
if not exist "webui\dist\index.html" goto setup
if not exist "python\autoscript_core\runtime_command.py" goto setup
"%py%" -B -c "import fastapi, paramiko, uvicorn, websockets, psutil, tkinter, pydantic; from pydantic import TypeAdapter" >nul 2>&1
if not errorlevel 1 goto start
:setup
echo Preparing ALAS Headless. First launch may take a few minutes.
where uv.exe >nul 2>&1
if errorlevel 1 goto python
uv run --no-project --python 3.11 scripts\python\bootstrap_alas_webui.py
if errorlevel 1 goto failed
goto start
:python
python -B scripts\python\bootstrap_alas_webui.py
if errorlevel 1 goto failed
:start
if not "%~1"=="" goto explicit
set "bundle=%ALAS_BUNDLE%"
if not defined bundle if exist ".venv\alas-bundle.txt" set /p "bundle="<".venv\alas-bundle.txt"
if defined bundle goto fallback
"%py%" -B scripts\python\run_alas_webui.py --control --open
goto done
:fallback
"%py%" -B scripts\python\run_alas_webui.py --control --default-bundle "%bundle%" --open
goto done
:explicit
"%py%" -B scripts\python\run_alas_webui.py --bundle "ALAS=%~1" --control --open
:done
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo See docs\operator-webui.zh-CN.md for installation and troubleshooting.
pause
popd
exit /b 1
