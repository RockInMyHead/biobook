@echo off
setlocal
set "venv=%LOCALAPPDATA%\BioLab Print Bridge\venv"
if not exist "%venv%\Scripts\python.exe" call :create_venv || exit /b 1
"%venv%\Scripts\python.exe" -c "from serial import Serial" 2>nul || (
    "%venv%\Scripts\python.exe" -m pip --disable-pip-version-check install -r "%~dp0requirements.txt" || exit /b 1
)
"%venv%\Scripts\python.exe" "%~dp0bridge.py" %*
exit /b %errorlevel%

:create_venv
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    python -m venv "%venv%"
    exit /b
)
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv "%venv%"
    exit /b
)
echo Install Python 3.10 or later from python.org and enable the Add Python to PATH option.
exit /b 1
