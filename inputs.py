"""Remote-control backends. Key names are browser KeyboardEvent.code values ("KeyA", "Enter"...).

Interface: start(), refresh(), move_abs(nx, ny), move_rel(dx, dy), button(i, down),
           wheel(dx, dy), key(name, down), combo(names), text(s), release_all(), close(),
           touchpad(points) when .has_touchpad, gesture(fingers, direction)
Mouse buttons follow the browser: 0 left, 1 middle, 2 right, 3 back, 4 forward.
Wheel values are notches in browser convention (positive dy = scroll down).
"""
import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("remote-screen")


# ======================================================================= Linux
class LinuxInput:
    def __init__(self, output=None):
        import uinput
        self.u = uinput
        self.vin = uinput.VirtualInput()
        try:
            self.tp = uinput.VirtualTouchpad()
        except OSError as e:
            log.warning("virtual touchpad unavailable: %s", e)
            self.tp = None
        self.output = output
        self.buttons = {0: uinput.BTN_LEFT, 1: uinput.BTN_MIDDLE, 2: uinput.BTN_RIGHT,
                        3: uinput.BTN_SIDE, 4: uinput.BTN_EXTRA}
        self.box = None
        self.hypr_sock = None
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        if sig:
            for cand in (Path(rt) / "hypr" / sig / ".socket.sock", Path("/tmp/hypr") / sig / ".socket.sock"):
                if cand.exists():
                    self.hypr_sock = str(cand)
                    break
        self._pending = None
        self._event = None
        self._task = None

    @property
    def name(self):
        return "uinput" + (" + touchpad" if self.tp else "") + (" + Hyprland IPC" if self.hypr_sock else "")

    @property
    def has_touchpad(self):
        return self.tp is not None

    def touchpad(self, points):
        """points: [[id, x, y], ...] = every finger currently down, in touchpad units from centre."""
        if self.tp:
            self.tp.frame({int(p[0]): (float(p[1]), float(p[2])) for p in points[:10]})

    def gesture(self, fingers, direction):
        """Fallback when the virtual touchpad is missing: switch workspaces on Hyprland."""
        if self.hypr_sock and direction in ("left", "right"):
            step = "+1" if direction == "left" else "-1"
            asyncio.get_running_loop().create_task(self._hypr(f"dispatch workspace r{step}"))

    async def start(self):
        self._event = asyncio.Event()
        self._task = asyncio.create_task(self._mover())
        await self.refresh()

    async def _hypr(self, cmd):
        reader, writer = await asyncio.open_unix_connection(self.hypr_sock)
        writer.write(cmd.encode())
        await writer.drain()
        data = await reader.read()
        writer.close()
        return data.decode(errors="replace")

    async def refresh(self):
        """Re-read the monitor layout (Hyprland) so absolute positions map correctly."""
        if not self.hypr_sock:
            return
        try:
            mons = json.loads(await self._hypr("j/monitors"))
        except Exception as e:  # noqa: BLE001
            log.warning("Hyprland IPC failed (%s); using the uinput tablet for positioning", e)
            self.hypr_sock = None
            return
        rects = []
        for m in mons:
            if self.output and m["name"] != self.output:
                continue
            w, h = m["width"] / m["scale"], m["height"] / m["scale"]
            if m.get("transform", 0) % 2:
                w, h = h, w
            rects.append((m["x"], m["y"], m["x"] + w, m["y"] + h))
        if rects:
            x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
            x1, y1 = max(r[2] for r in rects), max(r[3] for r in rects)
            self.box = (x0, y0, x1 - x0, y1 - y0)

    def move_abs(self, nx, ny):
        # coalesce: only the newest position matters if IPC is momentarily slower than input
        self._pending = (min(max(nx, 0.0), 1.0), min(max(ny, 0.0), 1.0))
        self._event.set()

    async def _mover(self):
        while True:
            await self._event.wait()
            self._event.clear()
            nx, ny = self._pending
            if self.hypr_sock and self.box:
                x, y, w, h = self.box
                try:
                    await self._hypr(f"dispatch movecursor {int(x + min(nx * w, w - 1))} {int(y + min(ny * h, h - 1))}")
                    continue
                except Exception as e:  # noqa: BLE001
                    log.warning("Hyprland movecursor failed: %s", e)
            self.vin.move_abs(nx, ny)

    def move_rel(self, dx, dy):
        self.vin.move_rel(dx, dy)

    def button(self, i, down):
        code = self.buttons.get(i)
        if code:
            self.vin.key(code, down)

    def wheel(self, dx, dy):
        self.vin.wheel(dx, dy)

    def key(self, name, down):
        code = self.u.KEYMAP.get(name)
        if code:
            self.vin.key(code, down)

    def combo(self, names):
        codes = [self.u.KEYMAP[n] for n in names if n in self.u.KEYMAP]
        if codes:
            self.vin.tap(codes)

    def text(self, s):
        for ch in s:
            if ch == "\r":
                continue
            hit = self.u.CHARMAP.get(ch)
            if hit:
                code, shift = hit
                self.vin.tap([self.u.SHIFT, code] if shift else [code])
            elif shutil.which("wtype"):
                subprocess.Popen(["wtype", ch])
            elif shutil.which("xdotool") and not os.environ.get("WAYLAND_DISPLAY"):
                subprocess.Popen(["xdotool", "type", "--", ch])
            else:
                log.debug("cannot type %r (install wtype for non-ASCII text)", ch)

    def release_all(self):
        self.vin.release_all()
        if self.tp:
            self.tp.release()

    def close(self):
        if self._task:
            self._task.cancel()
        self.vin.close()
        if self.tp:
            self.tp.close()


# ======================================================================= Windows
# KeyboardEvent.code -> (set-1 scancode, extended?)  -- or ("vk", virtual-key) for media keys
WIN_KEYS = {
    "Escape": (0x01, 0), "Digit1": (0x02, 0), "Digit2": (0x03, 0), "Digit3": (0x04, 0),
    "Digit4": (0x05, 0), "Digit5": (0x06, 0), "Digit6": (0x07, 0), "Digit7": (0x08, 0),
    "Digit8": (0x09, 0), "Digit9": (0x0A, 0), "Digit0": (0x0B, 0), "Minus": (0x0C, 0),
    "Equal": (0x0D, 0), "Backspace": (0x0E, 0), "Tab": (0x0F, 0), "KeyQ": (0x10, 0),
    "KeyW": (0x11, 0), "KeyE": (0x12, 0), "KeyR": (0x13, 0), "KeyT": (0x14, 0), "KeyY": (0x15, 0),
    "KeyU": (0x16, 0), "KeyI": (0x17, 0), "KeyO": (0x18, 0), "KeyP": (0x19, 0),
    "BracketLeft": (0x1A, 0), "BracketRight": (0x1B, 0), "Enter": (0x1C, 0),
    "ControlLeft": (0x1D, 0), "KeyA": (0x1E, 0), "KeyS": (0x1F, 0), "KeyD": (0x20, 0),
    "KeyF": (0x21, 0), "KeyG": (0x22, 0), "KeyH": (0x23, 0), "KeyJ": (0x24, 0), "KeyK": (0x25, 0),
    "KeyL": (0x26, 0), "Semicolon": (0x27, 0), "Quote": (0x28, 0), "Backquote": (0x29, 0),
    "ShiftLeft": (0x2A, 0), "Backslash": (0x2B, 0), "KeyZ": (0x2C, 0), "KeyX": (0x2D, 0),
    "KeyC": (0x2E, 0), "KeyV": (0x2F, 0), "KeyB": (0x30, 0), "KeyN": (0x31, 0), "KeyM": (0x32, 0),
    "Comma": (0x33, 0), "Period": (0x34, 0), "Slash": (0x35, 0), "ShiftRight": (0x36, 0),
    "NumpadMultiply": (0x37, 0), "AltLeft": (0x38, 0), "Space": (0x39, 0), "CapsLock": (0x3A, 0),
    "F1": (0x3B, 0), "F2": (0x3C, 0), "F3": (0x3D, 0), "F4": (0x3E, 0), "F5": (0x3F, 0),
    "F6": (0x40, 0), "F7": (0x41, 0), "F8": (0x42, 0), "F9": (0x43, 0), "F10": (0x44, 0),
    "ScrollLock": (0x46, 0), "Numpad7": (0x47, 0), "Numpad8": (0x48, 0), "Numpad9": (0x49, 0),
    "NumpadSubtract": (0x4A, 0), "Numpad4": (0x4B, 0), "Numpad5": (0x4C, 0), "Numpad6": (0x4D, 0),
    "NumpadAdd": (0x4E, 0), "Numpad1": (0x4F, 0), "Numpad2": (0x50, 0), "Numpad3": (0x51, 0),
    "Numpad0": (0x52, 0), "NumpadDecimal": (0x53, 0), "IntlBackslash": (0x56, 0),
    "F11": (0x57, 0), "F12": (0x58, 0),
    "NumpadEnter": (0x1C, 1), "ControlRight": (0x1D, 1), "NumpadDivide": (0x35, 1),
    "PrintScreen": (0x37, 1), "AltRight": (0x38, 1), "Home": (0x47, 1), "ArrowUp": (0x48, 1),
    "PageUp": (0x49, 1), "ArrowLeft": (0x4B, 1), "ArrowRight": (0x4D, 1), "End": (0x4F, 1),
    "ArrowDown": (0x50, 1), "PageDown": (0x51, 1), "Insert": (0x52, 1), "Delete": (0x53, 1),
    "MetaLeft": (0x5B, 1), "MetaRight": (0x5C, 1), "OSLeft": (0x5B, 1), "OSRight": (0x5C, 1),
    "ContextMenu": (0x5D, 1),
    "NumLock": ("vk", 0x90), "Pause": ("vk", 0x13), "AudioVolumeMute": ("vk", 0xAD),
    "AudioVolumeDown": ("vk", 0xAE), "AudioVolumeUp": ("vk", 0xAF), "MediaTrackNext": ("vk", 0xB0),
    "MediaTrackPrevious": ("vk", 0xB1), "MediaStop": ("vk", 0xB2), "MediaPlayPause": ("vk", 0xB3),
}


# Windows' own touchpad gestures, as keyboard shortcuts
WIN_GESTURES = {
    (3, "left"): ["AltLeft", "Tab"], (3, "right"): ["AltLeft", "ShiftLeft", "Tab"],
    (3, "up"): ["MetaLeft", "Tab"], (3, "down"): ["MetaLeft", "KeyD"],
    (4, "left"): ["ControlLeft", "MetaLeft", "ArrowRight"], (4, "right"): ["ControlLeft", "MetaLeft", "ArrowLeft"],
    (4, "up"): ["MetaLeft", "Tab"], (4, "down"): ["MetaLeft", "KeyD"],
}


class WindowsInput:
    name = "SendInput"
    has_touchpad = False  # Windows has no API to fake a precision touchpad; gestures become shortcuts

    def __init__(self, region):
        """region: callable returning the captured rect {left, top, width, height} in desktop px."""
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        self.region = region
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self.INPUT, self.MOUSEINPUT, self.KEYBDINPUT = INPUT, MOUSEINPUT, KEYBDINPUT
        self.user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        self.user32.SendInput.restype = wintypes.UINT
        self.pressed_keys = set()
        self.pressed_buttons = set()

    async def start(self):
        pass

    async def refresh(self):
        pass

    def _send(self, *inputs):
        arr = (self.INPUT * len(inputs))(*inputs)
        if self.user32.SendInput(len(inputs), arr, self.ct.sizeof(self.INPUT)) != len(inputs):
            # typically UIPI: the focused window belongs to an elevated (admin) app
            log.debug("SendInput blocked (error %d)", self.ct.get_last_error())

    def _mouse(self, flags, dx=0, dy=0, data=0):
        return self.INPUT(type=0, mi=self.MOUSEINPUT(dx=dx, dy=dy, mouseData=data & 0xFFFFFFFF, dwFlags=flags))

    def _kbd(self, vk=0, scan=0, flags=0):
        return self.INPUT(type=1, ki=self.KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags))

    def move_abs(self, nx, ny):
        r = self.region()
        px = r["left"] + min(max(nx, 0.0), 1.0) * (r["width"] - 1)
        py = r["top"] + min(max(ny, 0.0), 1.0) * (r["height"] - 1)
        gsm = self.user32.GetSystemMetrics
        vl, vt, vw, vh = gsm(76), gsm(77), max(gsm(78), 2), max(gsm(79), 2)  # virtual screen
        ax = round((px - vl) * 65535 / (vw - 1))
        ay = round((py - vt) * 65535 / (vh - 1))
        self._send(self._mouse(0x0001 | 0x4000 | 0x8000, ax, ay))  # MOVE | VIRTUALDESK | ABSOLUTE

    def move_rel(self, dx, dy):
        dx, dy = int(round(dx)), int(round(dy))
        if dx or dy:
            self._send(self._mouse(0x0001, dx, dy))

    def button(self, i, down):
        flags = {0: (0x02, 0x04), 1: (0x20, 0x40), 2: (0x08, 0x10), 3: (0x80, 0x100), 4: (0x80, 0x100)}
        if i not in flags:
            return
        data = {3: 1, 4: 2}.get(i, 0)  # XBUTTON1 / XBUTTON2
        self._send(self._mouse(flags[i][0 if down else 1], data=data))
        (self.pressed_buttons.add if down else self.pressed_buttons.discard)(i)

    def wheel(self, dx, dy):
        ev = []
        if dy:
            ev.append(self._mouse(0x0800, data=int(round(-dy * 120))))  # WHEEL: positive = up
        if dx:
            ev.append(self._mouse(0x1000, data=int(round(dx * 120))))   # HWHEEL: positive = right
        if ev:
            self._send(*ev)

    def key(self, name, down):
        k = WIN_KEYS.get(name)
        if not k:
            return
        up = 0 if down else 0x0002
        if k[0] == "vk":
            self._send(self._kbd(vk=k[1], flags=up))
        else:
            scan, ext = k
            self._send(self._kbd(scan=scan, flags=0x0008 | (0x0001 if ext else 0) | up))  # SCANCODE
        (self.pressed_keys.add if down else self.pressed_keys.discard)(name)

    def combo(self, names):
        names = [n for n in names if n in WIN_KEYS]
        for n in names:
            self.key(n, True)
        for n in reversed(names):
            self.key(n, False)

    def text(self, s):
        for ch in s:
            if ch == "\r":
                continue
            if ch == "\n":
                self.combo(["Enter"])
            elif ch == "\t":
                self.combo(["Tab"])
            else:
                units = ch.encode("utf-16-le")
                for i in range(0, len(units), 2):
                    u = int.from_bytes(units[i:i + 2], "little")
                    self._send(self._kbd(scan=u, flags=0x0004), self._kbd(scan=u, flags=0x0004 | 0x0002))

    def gesture(self, fingers, direction):
        combo = WIN_GESTURES.get((min(fingers, 4), direction))
        if combo:
            self.combo(combo)

    def release_all(self):
        for n in list(self.pressed_keys):
            self.key(n, False)
        for b in list(self.pressed_buttons):
            self.button(b, False)

    def close(self):
        self.release_all()


def pick(output, capture):
    """Create the input backend for this OS. Raises OSError/ImportError if unavailable."""
    if sys.platform == "win32":
        return WindowsInput(capture.region)
    return LinuxInput(output)
