#!/usr/bin/env bash
# Builds dist/windows/RemoteScreen.exe from Linux, using Windows Python inside Wine.
# WINEPREFIX must contain Python at C:\Py312 with: aiohttp qrcode mss pillow pyinstaller
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
: "${WINEPREFIX:?set WINEPREFIX to the Wine prefix with Windows Python installed}"
export WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml="
wine "$WINEPREFIX/drive_c/Py312/python.exe" -m PyInstaller --noconfirm --clean --onefile --noconsole \
    --name RemoteScreen --icon "$(winepath -w "$PWD/packaging/icon.ico")" --version-file "$(winepath -w "$PWD/packaging/version_info.txt")" \
    --distpath dist/windows --workpath build/windows --specpath build/windows \
    --add-data "$(winepath -w "$PWD/static");static" server.py
echo "✓ $(readlink -f dist/windows/RemoteScreen.exe)"
