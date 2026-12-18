#!/usr/bin/env bash
# Builds dist/linux/remote-screen: one self-contained file, no Python needed to run it.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
VENV=packaging/.venv-linux
if [[ ! -x $VENV/bin/python ]]; then
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q --disable-pip-version-check aiohttp qrcode mss pillow pyinstaller
fi
"$VENV/bin/pyinstaller" --noconfirm --clean --onefile --name remote-screen \
    --distpath dist/linux --workpath build/linux --specpath build/linux \
    --add-data "$PWD/static:static" --hidden-import uinput \
    server.py
echo "✓ $(readlink -f dist/linux/remote-screen)"
