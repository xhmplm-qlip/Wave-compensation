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

%PYTHON_EXE% "%~dp0analyze_laser_compensation.py" --input "%~dp0data_raw" --output "%~dp0output" --mode up --window-mode auto

echo.
echo Done.
echo EasyWave files are written to:
echo output\^<frequency folder^>\compensation\easywave_up_full_cycle.csv
echo.
echo If CSV files were placed directly in data_raw, use:
echo output\compensation\easywave_up_full_cycle.csv
echo.
pause
