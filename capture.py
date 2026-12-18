"""Screen capture backends. Each has: async grab(quality, scale) -> JPEG bytes, .scales, .name."""
import asyncio
import io
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor


class GrimCapture:
    """wlroots Wayland compositors (Hyprland, Sway, river, ...)."""
    name = "grim"
    # grim's downscaler gets ~5x slower below 0.75, so don't offer smaller sizes
    scales = [0.75, 0.85, 1.0]

    def __init__(self, output=None):
        self.output = output

    async def grab(self, quality, scale):
        cmd = ["grim", "-c", "-t", "jpeg", "-q", str(quality), "-s", f"{scale:g}"]
        if self.output:
            cmd += ["-o", self.output]
        cmd.append("-")
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        if proc.returncode != 0 or not out:
            raise RuntimeError(err.decode(errors="replace").strip() or f"grim exited {proc.returncode}")
        return out


class MssCapture:
    """Windows and X11, via the `mss` package + Pillow."""
    name = "mss"
    scales = [0.35, 0.5, 0.75, 1.0]

    def __init__(self, output=None):
        import mss  # noqa: F401  (fail early if missing)
        from PIL import Image  # noqa: F401
        self.output = output
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="capture")  # mss objects are per-thread
        self._sct = None
        self._region = None

    def region(self):
        """The captured rectangle in desktop pixels: dict(left, top, width, height)."""
        if self._region is None:  # mss handles are per-thread: ask the capture thread
            self._region = self._pool.submit(self._find_region).result()
        return self._region

    def _find_region(self):
        sct = self._get()
        mons = sct.monitors
        if self.output:
            idx = int(self.output)
            if not 1 <= idx < len(mons):
                raise RuntimeError(f"--output must be 1..{len(mons) - 1} on this system")
            return mons[idx]
        return mons[0]  # all monitors

    def _get(self):
        if self._sct is None:
            import mss
            try:
                self._sct = mss.mss(with_cursor=True)  # draws the cursor on Linux/X11
            except TypeError:
                self._sct = mss.mss()
        return self._sct

    def _grab(self, quality, scale):
        from PIL import Image
        sct = self._get()
        mon = self._region = self._find_region()
        shot = sct.grab(mon)
        img = Image.frombuffer("RGB", shot.size, shot.bgra, "raw", "BGRX", 0, 1)
        if sys.platform == "win32":
            _draw_windows_cursor(img, mon)
        if scale != 1:
            img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))),
                             Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        return buf.getvalue()

    async def grab(self, quality, scale):
        return await asyncio.get_running_loop().run_in_executor(self._pool, self._grab, quality, scale)


def _draw_windows_cursor(img, mon):
    """Screenshots on Windows don't include the mouse pointer; paint a simple arrow."""
    import ctypes
    from ctypes import wintypes
    from PIL import ImageDraw
    pt = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return
    x, y = pt.x - mon["left"], pt.y - mon["top"]
    if not (0 <= x < img.width and 0 <= y < img.height):
        return
    s = max(1.0, img.height / 1080)
    arrow = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
    pts = [(x + px * s, y + py * s) for px, py in arrow]
    ImageDraw.Draw(img).polygon(pts, fill="white", outline="black", width=max(1, int(s)))


def pick(output=None):
    """Choose the best capture backend for this machine."""
    if sys.platform == "win32":
        return MssCapture(output)
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("grim"):
        return GrimCapture(output)
    if os.environ.get("WAYLAND_DISPLAY"):
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "your desktop")
        raise SystemExit(f"Wayland capture needs `grim` and a wlroots compositor (Hyprland, Sway...). "
                         f"On {desktop}, log in to an X11 session instead.")
    if os.environ.get("DISPLAY"):
        return MssCapture(output)
    raise SystemExit("No display found to capture.")
