#!/usr/bin/env bash
# Installs Remote Screen for this user and adds it to the app launcher.
# Uses the standalone build (dist/linux/remote-screen) if present, else runs from source.
set -e
DIR="$(dirname "$(readlink -f "$0")")"
mkdir -p ~/.local/bin ~/.local/share/applications ~/.local/share/icons/hicolor/scalable/apps
if [[ -x "$DIR/dist/linux/remote-screen" ]]; then
    install -m 755 "$DIR/dist/linux/remote-screen" ~/.local/bin/remote-screen
    EXEC="$HOME/.local/bin/remote-screen"
else
    EXEC="python3 \"$DIR/server.py\""
fi
cp "$DIR/static/icon.svg" ~/.local/share/icons/hicolor/scalable/apps/remote-screen.svg
cat > ~/.local/share/applications/remote-screen.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=Remote Screen
GenericName=Screen sharing
Comment=Share and control this screen from your phone
Exec=$EXEC
Icon=remote-screen
Terminal=false
Categories=Network;RemoteAccess;
Keywords=remote;screen;share;vnc;phone;
DESKTOP
echo "Installed. Open 'Remote Screen' from your app launcher (command: $EXEC)."
