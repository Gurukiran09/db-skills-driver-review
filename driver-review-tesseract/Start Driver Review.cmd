@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto portable
set "CODEx_RUNTIME=C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1204-861-0_26.1204.861.0_x64__3k8sg7r9htsxt\dependencies"
if not exist "%CODEx_RUNTIME%\python\python.exe" goto setup
set "DRIVER_REVIEW_NODE=%CODEx_RUNTIME%\node\bin\node.exe"
set "NODE_PATH=%CODEx_RUNTIME%\node\node_modules"
"%CODEx_RUNTIME%\python\python.exe" app.py %*
goto finish
:portable
".venv\Scripts\python.exe" app.py %*
goto finish
:setup
echo Open README.md and complete the Windows setup first.
pause
exit /b 1
:finish
if errorlevel 1 pause
