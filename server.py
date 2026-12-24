#!/usr/bin/env python3
"""Remote Screen: share this computer's screen to a phone/browser and control it, on the LAN or over the internet.

Runs on Linux (Hyprland/Sway/... via grim, or X11 via mss) and Windows (mss + SendInput).
"""
import argparse
import asyncio
import hmac
import json
import logging
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from collections import deque
from pathlib import Path

if sys.stdout is None:  # pythonw.exe / --noconsole builds have no console: log to a file instead
    _logdir = Path(os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "remote-screen"
    try:
        _logdir.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(_logdir / "remote-screen.log", "w", buffering=1, encoding="utf-8")
    except OSError:
        sys.stdout = sys.stderr = open(os.devnull, "w")

from aiohttp import WSMsgType, web  # noqa: E402

import capture  # noqa: E402
import inputs  # noqa: E402
import tunnel  # noqa: E402

VERSION = "1.3"
log = logging.getLogger("remote-screen")
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
STATIC = BASE / "static"
DISCOVER_MAGIC = b"RSCREEN_DISCOVER"


def config_path():
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", Path.home()))
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return root / "remote-screen" / "config.json"


def load_config():
    try:
        return json.loads(config_path().read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2))
    if sys.platform != "win32":
        p.chmod(0o600)


# ---------------------------------------------------------------- frame pump
class Streamer:
    def __init__(self, backend, fps, quality, scale):
        self.backend = backend
        self.fps, self.quality = fps, quality
        self.scale = min(backend.scales, key=lambda s: abs(s - scale))
        self.frame = b""
        self.seq = 0
        self.viewers = 0
        self.wake = asyncio.Event()
        self.cond = asyncio.Condition()
        self.error = None

    def cfg(self):
        return {"fps": self.fps, "quality": self.quality, "scale": self.scale, "scales": self.backend.scales}

    def set_cfg(self, m):
        if "fps" in m:
            self.fps = min(max(int(m["fps"]), 1), 60)
        if "quality" in m:
            self.quality = min(max(int(m["quality"]), 10), 95)
        if "scale" in m:
            self.scale = min(self.backend.scales, key=lambda s: abs(s - float(m["scale"])))

    async def run(self):
        loop = asyncio.get_running_loop()
        unchanged = 0
        while True:
            if self.viewers <= 0:
                self.wake.clear()
                await self.wake.wait()
            t0 = loop.time()
            try:
                data = await self.backend.grab(self.quality, self.scale)
                self.error = None
            except Exception as e:  # noqa: BLE001
                if str(e) != self.error:
                    log.error("capture failed: %s", e)
                self.error = str(e)
                await asyncio.sleep(1)
                continue
            if data != self.frame:
                self.frame = data
                self.seq += 1
                unchanged = 0
                async with self.cond:
                    self.cond.notify_all()
            else:
                unchanged += 1
            delay = 1.0 / self.fps - (loop.time() - t0)
            if unchanged:  # static screen: back off gently, down to ~8 polls/s
                delay = max(delay, min(0.12, 0.01 * unchanged))
            await asyncio.sleep(max(0.0, delay))

    async def next_frame(self, after_seq):
        async with self.cond:
            await self.cond.wait_for(lambda: self.seq > after_seq)
            return self.seq, self.frame


class Pacing:
    """How many frames may be on their way to one viewer at once.

    One at a time keeps the delay lowest, and is right for a LAN. Over the internet it would cap the frame rate
    at one per round trip, so allow more while they don't queue up (the idea behind TCP Vegas).
    """
    def __init__(self, limit):
        self.limit = limit
        self.window = 1
        self.sent = deque()
        self.best = float("inf")
        self.changed = asyncio.Event()

    async def ready(self):
        while len(self.sent) >= self.window:
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), 3)
            except asyncio.TimeoutError:  # an ack got lost: carry on
                self.sent.clear()

    def on_send(self):
        self.sent.append(time.monotonic())

    def on_ack(self):
        if not self.sent:
            return
        took = max(time.monotonic() - self.sent.popleft(), 1e-4)
        self.best = min(self.best * 1.002, took)  # drifts up, to follow a connection that got slower
        queued = self.window * (took - self.best) / took
        if queued < 0.4:
            self.window = min(self.window + 1, self.limit)
        elif queued > 0.8:
            self.window = max(self.window - 1, 1)
        self.changed.set()


# ---------------------------------------------------------------- LAN discovery (used by the Android app)
class Discovery(asyncio.DatagramProtocol):
    def __init__(self, app):
        self.app = app
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.strip() == DISCOVER_MAGIC:
            reply = {"app": "remote-screen", "name": socket.gethostname(), "port": self.app.args.port,
                     "os": platform.system(), "version": VERSION}
            self.transport.sendto(json.dumps(reply).encode(), addr)


# ---------------------------------------------------------------- QR code (for the control window)
def qr_matrix(text):
    try:
        import qrcode
        qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(text)
        return qr.get_matrix()
    except ImportError:
        pass
    if shutil.which("qrencode"):
        out = subprocess.run(["qrencode", "-t", "ASCII", "-m", "0", text],
                             capture_output=True, text=True).stdout
        return [[line[i] == "#" for i in range(0, len(line), 2)] for line in out.splitlines() if line]
    return None


def qr_svg(text):
    m = qr_matrix(text)
    if not m:
        return None
    n = len(m)
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(m) for x, on in enumerate(row) if on)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 {n + 4} {n + 4}" shape-rendering="crispEdges">'
            f'<rect x="-2" y="-2" width="{n + 4}" height="{n + 4}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def lan_ips():
    ips = []
    if shutil.which("ip"):
        try:
            out = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, check=True).stdout
            for iface in json.loads(out):
                if iface.get("ifname") == "lo":
                    continue
                for a in iface.get("addr_info", []):
                    ips.append(a["local"])
        except Exception:  # noqa: BLE001
            pass
    if not ips:
        try:  # route lookup only; no packet is sent
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.254.254.254", 1))
            ips.append(s.getsockname()[0])
            s.close()
        except OSError:
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except OSError:
            pass
    # put typical home-LAN addresses first (skip docker/VPN bridges)
    return sorted(dict.fromkeys(ips), key=lambda ip: (not ip.startswith(("192.168.", "10.")), ip.startswith("172.")))


# ---------------------------------------------------------------- web app
class App:
    def __init__(self, args):
        self.args = args
        cfg = load_config()
        self.token = args.token or cfg.get("token")
        if not self.token:
            self.token = self.new_token()
        self.control = not args.view_only
        self.cap_backend = capture.pick(args.output)
        self.stream = Streamer(self.cap_backend, args.fps, args.quality, args.scale)
        self.inp = None
        self.input_error = None
        self.clients = {}  # ws -> info dict
        self.next_id = 1
        self.urls = []
        self.tunnel = tunnel.Tunnel(config_path().parent, self.print_internet_link)
        self.inet_key = None  # only valid for internet visitors, and only while internet access is on
        self.inet_runner = None
        self.inet_lock = asyncio.Lock()

    @staticmethod
    def random_key(length):
        return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(length))

    def new_token(self):
        tok = self.random_key(8)
        if not self.args.token:
            cfg = load_config()
            cfg["token"] = tok
            try:
                save_config(cfg)
            except OSError as e:
                log.warning("could not save config: %s", e)
        return tok

    # ---- internet access
    async def set_internet(self, on):
        """Publish the viewer through a tunnel, or stop doing so.

        Tunnel traffic arrives from 127.0.0.1, just like this computer's own control panel. So it gets a
        separate listener that has only the viewer on it, with a longer key of its own.
        """
        async with self.inet_lock:
            if on and self.tunnel.state not in ("off", "error"):
                return
            self.inet_key = None  # from here on nobody new gets in
            await self.disconnect([ws for ws, c in self.clients.items() if c["internet"]], 4002, b"disconnected by host")
            await self.tunnel.stop()
            if self.inet_runner:
                await self.inet_runner.cleanup()
                self.inet_runner = None
            if not on:
                return
            app = web.Application(middlewares=[no_stale_cache])
            self.add_viewer_routes(app, self.ws_internet)
            self.inet_runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
            await self.inet_runner.setup()
            await web.TCPSite(self.inet_runner, "127.0.0.1", 0).start()
            self.inet_key = self.random_key(20)
            self.tunnel.start(self.inet_runner.addresses[0][1])

    def internet_link(self):
        if self.tunnel.state == "on" and self.inet_key:
            return f"{self.tunnel.url}/?k={self.inet_key}"
        return None

    def print_internet_link(self):
        print(f"\n  Internet link (anyone who has it can connect):\n\n    {self.internet_link()}\n", flush=True)

    async def disconnect(self, sockets, code, message):
        """Close viewers with a reason. It's queued behind picture data, so give it a moment to get there."""
        closing = []
        for ws in sockets:
            if ws in self.clients:
                task = asyncio.create_task(ws.close(code=code, message=message))
                self.clients[ws]["closing"] = task  # serve_viewer waits for this before it drops the connection
                closing.append(task)
        if closing:
            await asyncio.wait(closing, timeout=3)

    # ---- client websocket
    def handle(self, m):
        t = m.get("t")
        if t == "cfg":
            self.stream.set_cfg(m)
            return
        if self.inp is None or not self.control:
            return
        inp = self.inp
        if t == "move":
            inp.move_abs(float(m["x"]), float(m["y"]))
        elif t == "rel":
            inp.move_rel(float(m["dx"]), float(m["dy"]))
        elif t == "btn":
            inp.button(int(m["b"]), bool(m["down"]))
        elif t == "wheel":
            inp.wheel(float(m.get("dx", 0)), float(m.get("dy", 0)))
        elif t == "key":
            inp.key(str(m["code"]), bool(m["down"]))
        elif t == "combo":
            inp.combo([str(c) for c in m["codes"]][:8])
        elif t == "text":
            inp.text(str(m["s"])[:4096])
        elif t == "tp":
            if getattr(inp, "has_touchpad", False):
                inp.touchpad(m["p"])
        elif t == "gesture":
            inp.gesture(int(m["n"]), str(m["dir"]))
        elif t == "release":
            inp.release_all()

    def hello(self):
        return {"t": "hello", "cfg": self.stream.cfg(), "host": socket.gethostname(),
                "control": self.inp is not None and self.control,
                "touchpad": bool(getattr(self.inp, "has_touchpad", False))}

    async def broadcast(self, obj):
        for ws in list(self.clients):
            try:
                await ws.send_json(obj)
            except Exception:  # noqa: BLE001
                pass

    async def ws(self, request):
        return await self.serve_viewer(request)

    async def ws_internet(self, request):
        return await self.serve_viewer(request, internet=True)

    async def serve_viewer(self, request, internet=False):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1 << 20, compress=False)
        await ws.prepare(request)
        peer = request.headers.get("Cf-Connecting-Ip", "internet")[:45] if internet else request.remote
        key = self.inet_key if internet else self.token  # read after the handshake: it may just have changed
        if not key or not hmac.compare_digest(request.query.get("k", "").encode(), key.encode()):
            log.warning("rejected %s (wrong access key)", peer)
            await asyncio.sleep(1)
            await ws.close(code=4001, message=b"bad token")
            return ws

        info = {"id": self.next_id, "addr": peer, "since": time.time(), "internet": internet,
                "agent": request.headers.get("User-Agent", "")[:200]}
        self.next_id += 1
        self.clients[ws] = info
        log.info("client connected: %s", peer)
        if self.inp:
            await self.inp.refresh()
        self.stream.viewers += 1
        self.stream.wake.set()
        pacing = Pacing(6 if internet else 1)

        async def sender():
            seq = 0
            try:
                while not ws.closed:
                    await pacing.ready()
                    seq, frame = await self.stream.next_frame(seq)
                    pacing.on_send()
                    await ws.send_bytes(frame)
            except (asyncio.CancelledError, ConnectionError):
                pass
            except Exception:  # noqa: BLE001
                log.exception("frame sender for %s failed", peer)

        await ws.send_json(self.hello())
        task = asyncio.create_task(sender())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    if m.get("t") == "ack":
                        pacing.on_ack()
                    else:
                        self.handle(m)
                        if m.get("t") == "cfg":
                            await self.broadcast({"t": "cfg", "cfg": self.stream.cfg()})
                except Exception as e:  # noqa: BLE001
                    log.warning("bad message from %s: %s (%r)", peer, e, msg.data[:200])
        finally:
            task.cancel()
            self.clients.pop(ws, None)
            self.stream.viewers -= 1
            if self.inp and not self.clients:
                self.inp.release_all()
            log.info("client disconnected: %s", peer)
        if "closing" in info:
            await asyncio.wait([info["closing"]], timeout=3)
        return ws

    # ---- pages
    def add_viewer_routes(self, app, ws_handler):
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", ws_handler)
        app.router.add_static("/static/", STATIC)

    async def index(self, request):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    # ---- host control panel (this computer only)
    def local_only(self, request, write=False):
        port = self.args.port
        local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if request.remote not in ("127.0.0.1", "::1") or request.host not in local_hosts:
            raise web.HTTPForbidden(text="The control panel only opens on this computer.")
        if write and request.headers.get("X-Remote-Screen") != "1":  # blocks cross-site form posts
            raise web.HTTPForbidden()

    async def host_page(self, request):
        self.local_only(request)
        return web.FileResponse(STATIC / "host.html", headers={"Cache-Control": "no-cache"})

    async def api_status(self, request):
        self.local_only(request)
        return web.json_response({
            "host": socket.gethostname(), "os": f"{platform.system()} {platform.release()}",
            "version": VERSION, "port": self.args.port, "key": self.token,
            "urls": [f"http://{ip}:{self.args.port}/?k={self.token}" for ip in lan_ips()],
            "control": self.control, "control_available": self.inp is not None,
            "input_error": self.input_error, "capture": self.cap_backend.name,
            "capture_error": self.stream.error,
            "input": getattr(self.inp, "name", None), "cfg": self.stream.cfg(),
            "clients": [{k: c[k] for k in ("id", "addr", "since", "agent", "internet")}
                        for c in self.clients.values()],
            "internet": {"state": self.tunnel.state, "percent": self.tunnel.percent,
                         "error": self.tunnel.error, "url": self.internet_link()},
        })

    async def api_qr(self, request):
        self.local_only(request)
        svg = qr_svg(request.query.get("u", ""))
        if not svg:
            raise web.HTTPNotFound()
        return web.Response(text=svg, content_type="image/svg+xml")

    async def api_action(self, request):
        self.local_only(request, write=True)
        body = await request.json()
        action = request.match_info["action"]
        if action == "control":
            self.control = bool(body.get("on"))
            if self.inp and not self.control:
                self.inp.release_all()
            await self.broadcast({"t": "control", "on": self.control and self.inp is not None})
        elif action == "internet":
            await self.set_internet(bool(body.get("on")))
        elif action == "kick":
            await self.disconnect([ws for ws, c in self.clients.items() if c["id"] == body.get("id")],
                                  4002, b"disconnected by host")
        elif action == "newkey":
            if self.args.token:
                raise web.HTTPConflict(text="key was fixed with --token")
            self.token = self.new_token()
            if self.inet_key:
                self.inet_key = self.random_key(20)
            await self.disconnect(list(self.clients), 4001, b"key changed")
        elif action == "quit":
            asyncio.get_running_loop().call_later(0.3, self.stop)
        else:
            raise web.HTTPNotFound()
        return web.json_response({"ok": True})

    def stop(self):
        raise web.GracefulExit()

    # ---- lifecycle
    async def on_startup(self, app):
        if not self.args.view_only:
            try:
                self.inp = inputs.pick(self.args.output, self.cap_backend)
                await self.inp.start()
                log.info("input: %s", self.inp.name)
            except (OSError, ImportError) as e:
                self.inp = None
                self.input_error = str(e)
                hint = (" Add yourself to the 'input' group (then log out/in)."
                        if sys.platform != "win32" else "")
                log.error("remote control unavailable: %s.%s", e, hint)
        log.info("capture: %s", self.cap_backend.name)
        app["capture"] = asyncio.create_task(self.stream.run())
        loop = asyncio.get_running_loop()
        try:
            app["discovery"], _ = await loop.create_datagram_endpoint(
                lambda: Discovery(self), local_addr=("0.0.0.0", self.args.port), allow_broadcast=True)
        except OSError as e:
            log.warning("LAN discovery disabled: %s", e)
        if self.args.internet:
            await self.set_internet(True)
        if not self.args.no_window:
            loop.call_later(0.2, open_app_window, f"http://127.0.0.1:{self.args.port}/host")

    async def on_shutdown(self, app):
        await self.set_internet(False)
        for ws in list(self.clients):  # don't let open viewers stall the exit
            await ws.close(code=1001, message=b"server stopped")

    async def on_cleanup(self, app):
        app["capture"].cancel()
        if "discovery" in app:
            app["discovery"].close()
        if self.inp:
            self.inp.close()


@web.middleware
async def no_stale_cache(request, handler):
    resp = await handler(request)
    if request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"  # revalidate, so updates show up right away
    return resp


# ---------------------------------------------------------------- control window
def open_app_window(url):
    """Open the control panel as a standalone app window (Chromium-family --app mode)."""
    cands = []
    if sys.platform == "win32":
        for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            root = os.environ.get(env)
            if root:
                cands += [Path(root) / "Microsoft/Edge/Application/msedge.exe",
                          Path(root) / "Google/Chrome/Application/chrome.exe",
                          Path(root) / "BraveSoftware/Brave-Browser/Application/brave.exe"]
        cands = [str(p) for p in cands if p.exists()]
    elif sys.platform == "darwin":
        cands = [p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                             "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge") if Path(p).exists()]
    else:
        for name in ("chromium", "google-chrome-stable", "google-chrome", "brave", "brave-browser",
                     "microsoft-edge-stable", "vivaldi-stable", "thorium-browser"):
            if shutil.which(name):
                cands.append(shutil.which(name))
    # A profile of its own, so the user's extensions (dark-mode recolourers and the like) can't touch the window.
    profile = config_path().parent / "window"
    for exe in cands:
        try:
            subprocess.Popen([exe, f"--app={url}", "--window-size=980,660", f"--user-data-dir={profile}",
                              "--disable-extensions", "--no-first-run", "--no-default-browser-check",
                              "--disable-features=msEdgeSidebarV2,msHubApps,msUndersideButton"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
        except OSError:
            continue
    webbrowser.open(url)


def already_running(port):
    """True if a Remote Screen server already answers on this port."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.5) as r:
            return "key" in json.loads(r.read().decode())
    except Exception:  # noqa: BLE001
        return False


def main():
    p = argparse.ArgumentParser(description="Share this screen to a phone/browser and control it.")
    p.add_argument("--host", default="0.0.0.0", help="address to listen on (default: all)")
    p.add_argument("--port", type=int, default=8765, help="TCP (web) and UDP (discovery) port")
    p.add_argument("--token", help="fixed access key (default: generated once and saved)")
    p.add_argument("--output", help="share one monitor: name on Wayland (eDP-1), number on Windows/X11 (1, 2...)")
    p.add_argument("--fps", type=int, default=30, help="max frames per second (default 30)")
    p.add_argument("--quality", type=int, default=60, help="JPEG quality 10-95 (default 60)")
    p.add_argument("--scale", type=float, default=0.75, help="image scale (default 0.75)")
    p.add_argument("--view-only", action="store_true", help="start with remote control disabled")
    p.add_argument("--internet", action="store_true",
                   help="start with internet access on (a temporary https link through Cloudflare)")
    p.add_argument("--no-window", action="store_true", help="don't open the control window (terminal only)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    if already_running(args.port):
        # launched again (e.g. from the app icon): just bring back the control window
        print(f"Remote Screen is already running on port {args.port}.")
        if not args.no_window:
            open_app_window(f"http://127.0.0.1:{args.port}/host")
        return

    if sys.platform == "win32":
        import ctypes
        try:  # real pixels on HiDPI screens, so capture and clicks line up
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()

    a = App(args)
    app = web.Application(middlewares=[no_stale_cache])
    a.add_viewer_routes(app, a.ws)
    app.router.add_get("/host", a.host_page)
    app.router.add_get("/api/status", a.api_status)
    app.router.add_get("/api/qr.svg", a.api_qr)
    app.router.add_post("/api/{action}", a.api_action)
    app.on_startup.append(a.on_startup)
    app.on_shutdown.append(a.on_shutdown)
    app.on_cleanup.append(a.on_cleanup)

    ips = lan_ips() if args.host in ("0.0.0.0", "::") else [args.host]
    urls = [f"http://{ip}:{args.port}/?k={a.token}" for ip in ips]
    print(f"\n  Remote Screen {VERSION} is running. Open on your phone / another PC:\n")
    for u in urls:
        print(f"    {u}")
    print(f"\n  access key: {a.token}    control panel: http://127.0.0.1:{args.port}/host\n")
    sys.stdout.flush()
    if urls and sys.stdout.isatty():
        try:
            import qrcode
            qr = qrcode.QRCode(border=1)
            qr.add_data(urls[0])
            qr.print_ascii(invert=True)
        except ImportError:
            if shutil.which("qrencode"):
                subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2", urls[0]])

    web.run_app(app, host=args.host, port=args.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
