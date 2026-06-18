@echo off
cd /d "%~dp0"

set "PYTHON_EXE=python"

python --version >nul 2>nul
if errorlevel 1 (
    py -3 --version >nul 2>nul
    if errorlevel 1 (
        echo Python was not found.
        echo Please install Python 3.10 or newer, then run install_requirements.bat.
        pause
        exit /b 1
    )
    set "PYTHON_EXE=py -3"
)

%PYTHON_EXE% "%~dp0laser_compensation_web_gui.py"
pause
