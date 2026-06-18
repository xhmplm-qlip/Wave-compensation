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

%PYTHON_EXE% "%~dp0analyze_laser_compensation.py" --input "%~dp0data_raw" --output "%~dp0output" --mode full --window-mode auto

echo.
echo Done. Output folder:
echo output
echo.
pause
