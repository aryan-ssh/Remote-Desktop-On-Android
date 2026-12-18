@echo off
rem Remote Screen for Windows: first run sets everything up, then starts sharing.
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setting up Remote Screen ^(first run only^)...
    %PY% -m venv .venv || goto :nopython
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" server.py %*
exit /b 0

:nopython
echo.
echo Python 3 is required. Install it from https://www.python.org/downloads/
echo ^(tick "Add python.exe to PATH" in the installer^), then run this again.
pause
exit /b 1
:fail
echo Installing the required packages failed.
pause
exit /b 1
