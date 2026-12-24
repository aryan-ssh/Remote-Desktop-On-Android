# Remote Screen

See and control your Linux or Windows computer from your phone or any browser, at home or over the internet.

![A phone showing and controlling the desktop of the laptop behind it](docs/preview.webp)

## Installation

### 1. Get the code

```
git clone https://github.com/aryan-ssh/Remote-Desktop-On-Android.git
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

## Use it away from home

> **Experimental.** Viewing over the internet has been tested from a Linux computer to a browser. Internet access
> on Windows, in the Android app, and controlling the mouse and keyboard through it are not tested yet.
> [Reports](https://github.com/aryan-ssh/Remote-Desktop-On-Android/issues) are welcome.

1. In the computer's window, turn on **Internet access**. The first time, this downloads Cloudflare's
   `cloudflared` (about 40 MB on Linux, 56 MB on Windows). The link appears after about 15 seconds.
2. Scan the new QR code, or click **Copy link** and send the link to yourself.
3. Open the link on any network, in a browser or with **Connect by address** in the Android app.

You don't need an account or any router changes. Two things to know before you leave:

- The link stops working when you turn Internet access off, quit Remote Screen or restart the computer,
  and the next one is different.
- The computer has to stay awake, so turn off automatic sleep.

**For an address that never changes**, install [Tailscale](https://tailscale.com/download) on the computer and
the phone and sign in to the same account on both. Then connect to the computer's `100.x.y.z` address, which
Remote Screen lists next to the others. Internet access can stay off.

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
revoke access. Traffic on your own network isn't encrypted, so only use networks you trust, or a VPN such
as Tailscale.

**Internet access** is off until you turn it on. Its link contains a separate, longer key, and anyone who has
the link can control the computer. Traffic is encrypted between each device and Cloudflare, but it passes
through Cloudflare's servers, which could technically read it. With Tailscale, only your own devices can.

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
--internet      start with Internet access on and print the link
--no-window     terminal only
```

## License

[MIT](LICENSE)
