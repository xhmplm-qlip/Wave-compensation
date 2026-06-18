@echo off
cd /d "%~dp0"

set "PYTHON_EXE=python"

python --version >nul 2>nul
if errorlevel 1 (
    set "PYTHON_EXE=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
)

if not exist "%PYTHON_EXE%" if not "%PYTHON_EXE%"=="python" (
    echo Python was not found. Please install Python and add it to PATH.
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0laser_compensation_web_gui.py"
