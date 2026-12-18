@echo off
rem Builds dist\windows\RemoteScreen.exe on a Windows PC (no Python needed to run the result).
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt pyinstaller || exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --noconsole ^
    --name RemoteScreen --icon "%CD%\packaging\icon.ico" --version-file "%CD%\packaging\version_info.txt" ^
    --distpath dist\windows --workpath build\windows --specpath build\windows ^
    --add-data "%CD%\static;static" server.py || exit /b 1
echo.
echo Done: dist\windows\RemoteScreen.exe
