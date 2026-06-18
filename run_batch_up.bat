@echo off
cd /d "%~dp0"

set "PYTHON_EXE=python"

python --version >nul 2>nul
if errorlevel 1 (
    set "PYTHON_EXE=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
)

if not exist "%PYTHON_EXE%" if not "%PYTHON_EXE%"=="python" (
    echo Python was not found. Please install Python and add it to PATH.
    if not "%CODEX_NO_PAUSE%"=="1" pause
    exit /b 1
)

echo Running batch analysis for data_raw CSV files. Mode: up
echo.
"%PYTHON_EXE%" "%~dp0analyze_laser_compensation.py" --input "%~dp0data_raw" --output "%~dp0output" --mode up --mod-freq 1e6 --window-mode theoretical

echo.
echo Done. Output folder:
echo output
echo.
if not "%CODEX_NO_PAUSE%"=="1" pause
