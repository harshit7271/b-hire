@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if exist "..\.venv\Scripts\python.exe" set "PYTHON_EXE=..\.venv\Scripts\python.exe"

echo ==================================================
echo   Starting BlingHire One-Click Demo Dashboard...
echo ==================================================
"%PYTHON_EXE%" demo_runner.py
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to start Demo Dashboard.
    pause
)
