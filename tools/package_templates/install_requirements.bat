@echo off
cd /d "%~dp0"

echo Checking Python...
set "PYTHON_EXE=python"

python --version >nul 2>nul
if errorlevel 1 (
    py -3 --version >nul 2>nul
    if errorlevel 1 (
        echo.
        echo Python was not found.
        echo Please install Python 3.10 or newer from https://www.python.org/
        echo During installation, enable "Add python.exe to PATH".
        pause
        exit /b 1
    )
    set "PYTHON_EXE=py -3"
)

%PYTHON_EXE% --version

echo.
echo Installing required Python packages...
%PYTHON_EXE% -m pip install --upgrade pip
%PYTHON_EXE% -m pip install -r requirements.txt

echo.
echo Done.
pause
