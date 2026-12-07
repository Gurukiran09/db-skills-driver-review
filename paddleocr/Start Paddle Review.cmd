@echo off
setlocal
cd /d "%~dp0"
set "PADDLE_PROJECT_ENV=.venv"
if exist ".venv-path" set /p PADDLE_PROJECT_ENV=<".venv-path"
if not exist "%PADDLE_PROJECT_ENV%\Scripts\python.exe" (
  echo Complete the setup in README.md before starting the app.
  pause
  exit /b 1
)
"%PADDLE_PROJECT_ENV%\Scripts\python.exe" app.py %*
if errorlevel 1 pause
