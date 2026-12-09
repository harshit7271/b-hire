@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if exist "..\.venv\Scripts\python.exe" set "PYTHON_EXE=..\.venv\Scripts\python.exe"

echo ==================================================
echo   Running BlingHire E2E Demo (Headed Mode)...
echo ==================================================
"%PYTHON_EXE%" -m pytest -m e2e --headed

echo.
if errorlevel 1 (
    echo ==================================================
    echo   DEMO RUN FAILED - Check artifacts\screenshots
    echo ==================================================
) else (
    echo ==================================================
    echo   DEMO RUN PASSED SUCCESSFULLY
    echo ==================================================
)
pause
