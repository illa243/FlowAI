@echo off
setlocal
set "FLOWAI_ROOT=%~dp0"
set "FLOWAI_PYTHONW=%FLOWAI_ROOT%.venv\Scripts\pythonw.exe"

if not exist "%FLOWAI_PYTHONW%" (
  echo FlowAI is not installed yet. Running install.ps1...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%FLOWAI_ROOT%install.ps1"
  if errorlevel 1 (
    pause
    exit /b 1
  )
)

cd /d "%FLOWAI_ROOT%" || exit /b 1
rem start detaches the process so the command window can close immediately.
rem pythonw.exe runs without opening a console.
start "" "%FLOWAI_PYTHONW%" -m flowai
if errorlevel 1 exit /b 1
exit /b 0
