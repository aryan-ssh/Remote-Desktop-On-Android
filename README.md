# Remote Screen

See and control your computer from your phone or from any browser on your network.

- **Computer side:** Linux and Windows. It opens a small control window with a QR code, the access key, connected devices and an on/off switch for control.
- **Phone side:** the Android app `RemoteScreen.apk`, or any browser (Android, iPhone, another PC).

## Computer

### Standalone apps (no Python needed)
| System  | File | How to run |
|---------|------|------------|
| Windows | `dist/windows/RemoteScreen.exe` | Double-click it. Allow it through Windows Firewall (Private networks) when asked. |
| Linux   | `dist/linux/remote-screen` | Run it, or run `./install-linux.sh` to install it and add **Remote Screen** to your app launcher. |

Each one opens the control window, which has the QR code, the access key and the connected devices.
Launching the app again while it's already running just brings the window back. To quit, use
**Stop sharing** in the window.

Linux still needs these system pieces: `grim` (wlroots Wayland: Hyprland, Sway, river) or an X11
session, and access to `/dev/uinput` for control (be in the `input` group). Optional: `wtype`
for typing non-ASCII text.

Windows won't let any app inject Ctrl+Alt+Del or control UAC prompts and admin windows.

### Building the apps
- **Linux:** `packaging/build-linux.sh` → `dist/linux/remote-screen`
- **Windows, on a Windows PC:** `build-windows.bat` → `dist\windows\RemoteScreen.exe`
- **Windows, from Linux:** `WINEPREFIX=... packaging/build-windows-wine.sh`, using a Wine prefix with
  Windows Python at `C:\Py312` (`pip install aiohttp qrcode mss pillow pyinstaller`)
- **Android:** `android/build.sh` → `RemoteScreen.apk` (needs the Android SDK in `~/Android/Sdk`)

### From source
- **Linux:** `./remote-screen` or `python3 server.py` (needs `aiohttp`)
- **Windows:** install Python 3, then double-click `RemoteScreen.bat`. The first run installs what it needs.

### Options
```
--port 8765        TCP (web) + UDP (phone app discovery) port
--token KEY        fixed access key (default: generated once, saved in the config folder)
--output NAME      one monitor only: eDP-1 on Wayland, 1/2/... on Windows/X11
--view-only        start with control off
--no-window        terminal only, no control window
```

## Phone

**Android app:** install `RemoteScreen.apk` (allow "install unknown apps" for your file manager).
It finds computers on your Wi-Fi automatically. Scanning the QR code with the camera also opens
straight into the app. To rebuild it: `android/build.sh` (needs the Android SDK in `~/Android/Sdk`).

**Browser:** open the URL shown in the control window.

| Direct mode (default)           | Trackpad mode                         |
|---------------------------------|---------------------------------------|
| tap → click at that point       | slide → move cursor                   |
| long-press → right click        | tap → click                           |
| drag → mouse drag               | double-tap + slide → drag             |
| 2-finger drag → scroll          | 2-finger drag → scroll                |
| 2-finger tap → right click      | 2-finger tap → right click            |
| 3-finger tap → middle click     | 3-finger tap → middle click           |

**3- and 4-finger gestures**
- **Linux:** the server creates a virtual touchpad. In trackpad mode, every touch goes to it; in
  direct mode, only 3+ finger touches do. Your compositor applies its own touchpad settings, so
  tap-to-click, natural scrolling and your 3/4-finger gestures (switching workspaces, overview...)
  work the same as on your laptop touchpad.
- **Windows:** the swipes are sent as Windows' standard touchpad shortcuts:

  | Gesture | 3 fingers | 4 fingers |
  |---------|-----------|-----------|
  | left/right | switch apps (Alt+Tab) | switch virtual desktops |
  | up | Task View | Task View |
  | down | show desktop | show desktop |

If your phone has its own 3-finger gestures (such as a screenshot swipe), turn them off in the
phone's settings, or Android will take those touches first.

Toolbar: ⌨️ opens the phone keyboard. Ctrl/Alt/Shift/Super are one-shot (tap Ctrl, then tap C).
**Keys** has Esc, arrows, F-keys, Alt+Tab, copy/paste, and media keys. 🔍 lets you pan/pinch-zoom the
view (double-click it to reset). ⚙️ sets quality, resolution and FPS.

## Security
Anyone on your network who has the access key can control the computer. Use **New access key** in
the control window to revoke access. Traffic is unencrypted HTTP, so only use it on networks you
trust. For remote access, use a VPN such as Tailscale or WireGuard.
