"""Tiny pure-Python /dev/uinput wrapper (no third-party deps).

Creates two virtual devices:
  * "remote-screen kbd+mouse": every keyboard key, mouse buttons, relative motion, wheels
  * "remote-screen tablet":     absolute pointer (ABS_X/ABS_Y 0..65535), used for
                                absolute positioning when the compositor has no IPC for it
"""
import fcntl
import os
import struct

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0x00, 0x01, 0x02, 0x03
SYN_REPORT = 0
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES = 0x0B, 0x0C
ABS_X, ABS_Y = 0x00, 0x01
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE, BTN_EXTRA = 0x110, 0x111, 0x112, 0x113, 0x114
BUS_USB = 0x03
ABS_MAX = 65535
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
BTN_TOUCH, BTN_TOOL_FINGER, BTN_TOOL_QUINTTAP = 0x14A, 0x145, 0x148
BTN_TOOL_DOUBLETAP, BTN_TOOL_TRIPLETAP, BTN_TOOL_QUADTAP = 0x14D, 0x14E, 0x14F
INPUT_PROP_POINTER = 0x00


def _IO(nr):
    return (ord("U") << 8) | nr


def _IOW(nr, size):
    return (1 << 30) | (size << 16) | (ord("U") << 8) | nr


UI_DEV_CREATE = _IO(1)
UI_DEV_DESTROY = _IO(2)
UI_DEV_SETUP = _IOW(3, struct.calcsize("HHHH80sI"))  # struct uinput_setup
UI_ABS_SETUP = _IOW(4, struct.calcsize("H2xiiiiii"))  # struct uinput_abs_setup
UI_SET_EVBIT = _IOW(100, 4)
UI_SET_KEYBIT = _IOW(101, 4)
UI_SET_RELBIT = _IOW(102, 4)
UI_SET_ABSBIT = _IOW(103, 4)
UI_SET_PROPBIT = _IOW(110, 4)

_EVENT = struct.Struct("llHHi")  # struct input_event (64-bit timeval + type, code, value)


class _Device:
    def __init__(self, name, product, keys=(), rels=(), abses=(), props=()):
        """abses: axis codes (range 0..ABS_MAX) or (code, min, max, resolution) tuples."""
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        for p in props:
            fcntl.ioctl(self.fd, UI_SET_PROPBIT, p)
        if keys:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            for k in keys:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, k)
        if rels:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
            for r in rels:
                fcntl.ioctl(self.fd, UI_SET_RELBIT, r)
        if abses:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for a in abses:
                code, lo, hi, res = a if isinstance(a, tuple) else (a, 0, ABS_MAX, 0)
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
                fcntl.ioctl(self.fd, UI_ABS_SETUP, struct.pack("H2xiiiiii", code, 0, lo, hi, 0, 0, res))
        setup = struct.pack("HHHH80sI", BUS_USB, 0x1209, product, 1, name.encode()[:79], 0)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)

    def emit(self, events):
        """events: iterable of (type, code, value); a SYN_REPORT is appended."""
        buf = b"".join(_EVENT.pack(0, 0, t, c, v) for t, c, v in events)
        os.write(self.fd, buf + _EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0))

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


class VirtualInput:
    MOUSE_BUTTONS = (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE, BTN_EXTRA)

    def __init__(self):
        self.main = _Device(
            "remote-screen kbd+mouse", 0x5201,
            keys=list(range(1, 249)) + list(self.MOUSE_BUTTONS),
            rels=(REL_X, REL_Y, REL_WHEEL, REL_HWHEEL, REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES),
        )
        self.tablet = _Device(
            "remote-screen tablet", 0x5202,
            keys=(BTN_LEFT, BTN_RIGHT, BTN_MIDDLE),
            abses=(ABS_X, ABS_Y),
        )
        self.pressed = set()
        self._wheel_acc = [0.0, 0.0]

    # --- pointer -------------------------------------------------------
    def move_abs(self, nx, ny):
        x = round(min(max(nx, 0.0), 1.0) * ABS_MAX)
        y = round(min(max(ny, 0.0), 1.0) * ABS_MAX)
        self.tablet.emit([(EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y)])

    def move_rel(self, dx, dy):
        dx, dy = int(round(dx)), int(round(dy))
        if dx or dy:
            self.main.emit([(EV_REL, REL_X, dx), (EV_REL, REL_Y, dy)])

    def wheel(self, dx, dy):
        """dx/dy in notches, browser convention (positive dy = scroll down)."""
        events = []
        for axis, val, hi, lo, sign in ((0, dy, REL_WHEEL_HI_RES, REL_WHEEL, -1),
                                        (1, dx, REL_HWHEEL_HI_RES, REL_HWHEEL, 1)):
            if not val:
                continue
            hires = int(round(val * 120)) * sign
            if not hires:
                continue
            events.append((EV_REL, hi, hires))
            self._wheel_acc[axis] += hires
            notches = int(self._wheel_acc[axis] / 120)
            if notches:
                self._wheel_acc[axis] -= notches * 120
                events.append((EV_REL, lo, notches))
        if events:
            self.main.emit(events)

    # --- keys / buttons ------------------------------------------------
    def key(self, code, down):
        if down:
            self.pressed.add(code)
        else:
            self.pressed.discard(code)
        self.main.emit([(EV_KEY, code, 1 if down else 0)])

    def tap(self, codes):
        for c in codes:
            self.key(c, True)
        for c in reversed(codes):
            self.key(c, False)

    def release_all(self):
        for c in list(self.pressed):
            self.key(c, False)

    def close(self):
        self.release_all()
        self.main.close()
        self.tablet.close()


class VirtualTouchpad:
    """A multitouch touchpad. Phone touches are replayed on it, so the compositor (libinput)
    applies the user's own touchpad settings: tap-to-click, scrolling, 3/4-finger gestures."""
    W, H = 8000, 5000   # surface units; phone coordinates are centred in it (no palm edges)
    RES = 6             # units per mm: 1 CSS px on a phone ~ 0.16 mm ~ 1 unit
    SLOTS = 10
    TOOLS = (BTN_TOOL_FINGER, BTN_TOOL_DOUBLETAP, BTN_TOOL_TRIPLETAP, BTN_TOOL_QUADTAP, BTN_TOOL_QUINTTAP)

    def __init__(self):
        self.dev = _Device(
            "remote-screen touchpad", 0x5203,
            keys=(BTN_LEFT, BTN_RIGHT, BTN_TOUCH) + self.TOOLS,
            abses=((ABS_X, 0, self.W, self.RES), (ABS_Y, 0, self.H, self.RES),
                   (ABS_MT_SLOT, 0, self.SLOTS - 1, 0), (ABS_MT_TRACKING_ID, 0, 65535, 0),
                   (ABS_MT_POSITION_X, 0, self.W, self.RES), (ABS_MT_POSITION_Y, 0, self.H, self.RES)),
            props=(INPUT_PROP_POINTER,),
        )
        self.slots = {}      # client touch id -> slot
        self._next_tid = 1

    def frame(self, touches):
        """touches: {id: (x, y)} offsets in units from the surface centre; the full current set."""
        ev = []
        for tid in [t for t in self.slots if t not in touches]:  # lifted fingers
            ev += [(EV_ABS, ABS_MT_SLOT, self.slots.pop(tid)), (EV_ABS, ABS_MT_TRACKING_ID, -1)]
        first = None
        for tid, (x, y) in touches.items():
            x = int(min(max(self.W / 2 + x, 0), self.W))
            y = int(min(max(self.H / 2 + y, 0), self.H))
            if tid not in self.slots:
                free = next((s for s in range(self.SLOTS) if s not in self.slots.values()), None)
                if free is None:
                    continue
                self.slots[tid] = free
                ev += [(EV_ABS, ABS_MT_SLOT, free), (EV_ABS, ABS_MT_TRACKING_ID, self._next_tid)]
                self._next_tid = self._next_tid % 65535 + 1
            else:
                ev.append((EV_ABS, ABS_MT_SLOT, self.slots[tid]))
            ev += [(EV_ABS, ABS_MT_POSITION_X, x), (EV_ABS, ABS_MT_POSITION_Y, y)]
            if first is None:
                first = (x, y)
        n = len(self.slots)
        ev.append((EV_KEY, BTN_TOUCH, 1 if n else 0))
        for i, tool in enumerate(self.TOOLS):
            ev.append((EV_KEY, tool, 1 if n == i + 1 or (i == 4 and n > 5) else 0))
        if first:
            ev += [(EV_ABS, ABS_X, first[0]), (EV_ABS, ABS_Y, first[1])]
        self.dev.emit(ev)

    def release(self):
        if self.slots:
            self.frame({})

    def close(self):
        self.release()
        self.dev.close()


# KeyboardEvent.code -> Linux input keycode
KEYMAP = {
    "Escape": 1, "Digit1": 2, "Digit2": 3, "Digit3": 4, "Digit4": 5, "Digit5": 6, "Digit6": 7,
    "Digit7": 8, "Digit8": 9, "Digit9": 10, "Digit0": 11, "Minus": 12, "Equal": 13,
    "Backspace": 14, "Tab": 15, "KeyQ": 16, "KeyW": 17, "KeyE": 18, "KeyR": 19, "KeyT": 20,
    "KeyY": 21, "KeyU": 22, "KeyI": 23, "KeyO": 24, "KeyP": 25, "BracketLeft": 26,
    "BracketRight": 27, "Enter": 28, "ControlLeft": 29, "KeyA": 30, "KeyS": 31, "KeyD": 32,
    "KeyF": 33, "KeyG": 34, "KeyH": 35, "KeyJ": 36, "KeyK": 37, "KeyL": 38, "Semicolon": 39,
    "Quote": 40, "Backquote": 41, "ShiftLeft": 42, "Backslash": 43, "KeyZ": 44, "KeyX": 45,
    "KeyC": 46, "KeyV": 47, "KeyB": 48, "KeyN": 49, "KeyM": 50, "Comma": 51, "Period": 52,
    "Slash": 53, "ShiftRight": 54, "NumpadMultiply": 55, "AltLeft": 56, "Space": 57,
    "CapsLock": 58, "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63, "F6": 64, "F7": 65,
    "F8": 66, "F9": 67, "F10": 68, "NumLock": 69, "ScrollLock": 70, "Numpad7": 71,
    "Numpad8": 72, "Numpad9": 73, "NumpadSubtract": 74, "Numpad4": 75, "Numpad5": 76,
    "Numpad6": 77, "NumpadAdd": 78, "Numpad1": 79, "Numpad2": 80, "Numpad3": 81,
    "Numpad0": 82, "NumpadDecimal": 83, "IntlBackslash": 86, "F11": 87, "F12": 88,
    "NumpadEnter": 96, "ControlRight": 97, "NumpadDivide": 98, "PrintScreen": 99,
    "AltRight": 100, "Home": 102, "ArrowUp": 103, "PageUp": 104, "ArrowLeft": 105,
    "ArrowRight": 106, "End": 107, "ArrowDown": 108, "PageDown": 109, "Insert": 110,
    "Delete": 111, "AudioVolumeMute": 113, "AudioVolumeDown": 114, "AudioVolumeUp": 115,
    "NumpadEqual": 117, "Pause": 119, "MetaLeft": 125, "MetaRight": 126, "OSLeft": 125,
    "OSRight": 126, "ContextMenu": 127, "MediaTrackNext": 163, "MediaPlayPause": 164,
    "MediaTrackPrevious": 165, "MediaStop": 166,
}
SHIFT = KEYMAP["ShiftLeft"]

# character -> (keycode, needs_shift), US QWERTY layout
CHARMAP = {}
for _c in "abcdefghijklmnopqrstuvwxyz":
    CHARMAP[_c] = (KEYMAP["Key" + _c.upper()], False)
    CHARMAP[_c.upper()] = (KEYMAP["Key" + _c.upper()], True)
for _i, (_plain, _shifted) in enumerate(zip("1234567890", "!@#$%^&*()")):
    CHARMAP[_plain] = (KEYMAP["Digit" + _plain], False)
    CHARMAP[_shifted] = (KEYMAP["Digit" + _plain], True)
for _code, _plain, _shifted in (
    ("Minus", "-", "_"), ("Equal", "=", "+"), ("BracketLeft", "[", "{"),
    ("BracketRight", "]", "}"), ("Backslash", "\\", "|"), ("Semicolon", ";", ":"),
    ("Quote", "'", '"'), ("Backquote", "`", "~"), ("Comma", ",", "<"),
    ("Period", ".", ">"), ("Slash", "/", "?"),
):
    CHARMAP[_plain] = (KEYMAP[_code], False)
    CHARMAP[_shifted] = (KEYMAP[_code], True)
CHARMAP[" "] = (KEYMAP["Space"], False)
CHARMAP["\n"] = (KEYMAP["Enter"], False)
CHARMAP["\t"] = (KEYMAP["Tab"], False)
