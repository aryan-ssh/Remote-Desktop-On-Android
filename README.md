# Remote Screen

See and control your Linux or Windows computer from your phone, or from any browser on your network.

## Installation

### 1. Get the code

```
git clone https://github.com/pixel-Neko/Remote-Desktop-On-Android.git
cd Remote-Desktop-On-Android
```

### 2. Build and run it on your computer

You need Python 3 and an internet connection for the first build.

**Windows**
1. Double-click `build-windows.bat` and wait for it to finish.
2. Open `dist\windows\RemoteScreen.exe`, which the build just created.
3. If the firewall asks, allow **Private networks**.

**Linux**
1. Build the app:
   ```
   packaging/build-linux.sh
   ```
2. Run it:
   ```
   dist/linux/remote-screen
   ```
3. Optional: run `./install-linux.sh` to add it to your app launcher.
4. If you can see the screen but not control it, run `sudo usermod -aG input $USER`, then log out and back in.

On Wayland you also need `grim`, and a wlroots compositor such as Hyprland or Sway. X11 works too.

### 3. Connect your phone

1. Connect the phone to the same network as the computer.
2. **Android:** copy `RemoteScreen.apk` from this folder to your phone and install it. Allow "install unknown apps" if asked.
   **iPhone or another PC:** skip this step and use the browser.
3. Scan the QR code shown on the computer, or open the URL shown there.

To quit, click **Stop sharing** in the computer's window.

## Controls

| Action       | Direct mode (default) | Trackpad mode      |
|--------------|-----------------------|--------------------|
| Move cursor  | –                     | slide              |
| Click        | tap                   | tap                |
| Right click  | long-press or 2-finger tap | 2-finger tap  |
| Middle click | 3-finger tap          | 3-finger tap       |
| Drag         | drag                  | double-tap + slide |
| Scroll       | 2-finger drag         | 2-finger drag      |

3- and 4-finger swipes work like touchpad gestures. If your phone uses them for something else, such
as screenshots, turn that off in its settings.

## Security

Anyone on your network with the access key can control the computer. Click **New access key** to
revoke access. Traffic isn't encrypted, so only use networks you trust, or a VPN such as Tailscale.

Windows doesn't allow remote control of UAC prompts, admin windows or Ctrl+Alt+Del.

## For developers

**Run without building**
- Linux: `./remote-screen` (needs Python 3 and `aiohttp`)
- Windows: `RemoteScreen.bat` (needs Python 3)

**Other builds**

| App | Command | Output |
|-----|---------|--------|
| Windows, from Linux | `packaging/build-windows-wine.sh` (setup notes in the script) | `dist/windows/RemoteScreen.exe` |
| Android | `android/build.sh` (needs the Android SDK in `~/Android/Sdk`) | `RemoteScreen.apk` |

**Options**
```
--port 8765     port to use
--token KEY     fixed access key
--output NAME   share one monitor only (eDP-1 on Wayland, 1/2/... on Windows and X11)
--view-only     start with control off
--no-window     terminal only
```
