"""Internet access: publishes a local port at a temporary https address with Cloudflare's `cloudflared`.

These "quick tunnels" need no account and no router changes: the computer only makes outgoing connections.
The address is random and lasts until the tunnel is stopped.
"""
import asyncio
import hashlib
import logging
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import aiohttp

log = logging.getLogger("remote-screen")

RELEASE = "2026.12.2"
DOWNLOAD = f"https://github.com/cloudflare/cloudflared/releases/download/{RELEASE}/"
BUILDS = {  # (system, machine): (file, sha256). Update the hashes together with RELEASE.
    ("linux", "x86_64"): ("cloudflared-linux-amd64",
                          "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"),
    ("linux", "aarch64"): ("cloudflared-linux-arm64",
                           "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947"),
    ("win32", "amd64"): ("cloudflared-windows-amd64.exe",
                         "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"),
}
ADDRESS = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
START_TIMEOUT = 60
NAME_SERVER = "kevin.ns.cloudflare.com"  # serves trycloudflare.com
DNS_TIMEOUT = 45


class Tunnel:
    def __init__(self, directory, on_ready=None):
        self.dir = Path(directory)
        self.on_ready = on_ready
        self.state = "off"  # off | downloading | starting | on | error
        self.percent = 0
        self.url = None
        self.error = None
        self._task = None

    def start(self, port):
        self.state, self.url, self.error, self.percent = "starting", None, None, 0
        self._task = asyncio.create_task(self._run(port))

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self.state, self.url, self.error = "off", None, None

    async def _run(self, port):
        try:
            await self._serve(await self._program(), port)
        except (OSError, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as e:
            self.state, self.url = "error", None
            self.error = str(e) or type(e).__name__
            log.error("internet access failed: %s", self.error)

    # ---- the cloudflared program
    async def _program(self):
        installed = shutil.which("cloudflared")
        if installed:
            return installed
        build = BUILDS.get((sys.platform, platform.machine().lower()))
        if not build:
            raise RuntimeError("Install cloudflared on this computer first, then try again.")
        name, sha256 = build
        path = self.dir / f"cloudflared-{RELEASE}{'.exe' if sys.platform == 'win32' else ''}"
        if not path.exists():
            await self._download(DOWNLOAD + name, sha256, path)
        return str(path)

    async def _download(self, url, sha256, path):
        log.info("downloading %s", url)
        self.state = "downloading"
        self.dir.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        digest, done = hashlib.sha256(), 0
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=30)
        try:
            async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as http:
                async with http.get(url) as r:
                    r.raise_for_status()
                    size = r.content_length or 0
                    with open(part, "wb") as f:
                        async for chunk in r.content.iter_chunked(1 << 18):
                            f.write(chunk)
                            digest.update(chunk)
                            done += len(chunk)
                            self.percent = done * 100 // size if size else 0
            if digest.hexdigest() != sha256:
                raise RuntimeError("The cloudflared download was damaged. Try again.")
            part.chmod(0o755)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)

    # ---- running it
    async def _serve(self, exe, port):
        self.state = "starting"
        self.dir.mkdir(parents=True, exist_ok=True)
        # Quick tunnels don't start if the user has a cloudflared config of their own, so point at an empty one.
        config = self.dir / "cloudflared.yml"
        config.write_text("")
        proc = await asyncio.create_subprocess_exec(
            exe, "tunnel", "--no-autoupdate", "--config", str(config), "--grace-period", "1s",
            "--url", f"http://127.0.0.1:{port}",
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            try:
                await asyncio.wait_for(self._wait_ready(proc), START_TIMEOUT)
            except asyncio.TimeoutError:
                raise RuntimeError("Cloudflare did not answer. Check the internet connection and try again.") from None
            await self._wait_dns(self.url.split("//")[1])
            self.state = "on"
            log.info("internet access is on: %s", self.url)
            if self.on_ready:
                self.on_ready()
            async for _ in proc.stderr:  # keep the pipe empty; it reconnects by itself after network drops
                pass
            raise RuntimeError("The tunnel stopped. Turn internet access on again for a new link.")
        finally:
            if proc.returncode is None:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    proc.kill()
                except ProcessLookupError:
                    pass

    async def _wait_ready(self, proc):
        last_error = ""
        async for raw in proc.stderr:
            line = raw.decode(errors="replace").strip()
            log.debug("cloudflared: %s", line)
            m = ADDRESS.search(line)
            if m and not self.url:
                self.url = m.group()
            if " ERR " in line and "was empty" not in line:
                last_error = line.split(" ERR ", 1)[1]
            if self.url and "Registered tunnel connection" in line:
                return
        raise RuntimeError(f"cloudflared stopped: {last_error or 'no reason given'}"[:300])

    async def _wait_dns(self, name):
        """Wait until the new address exists in DNS, usually 5 to 10 seconds.

        Anyone who opens the link before that gets "no such address", and their network remembers it for up to a
        minute. This asks Cloudflare's name server directly, because asking any other would cause just that.
        At first its answers switch between yes and no, so wait until they have been yes for 3 seconds.
        """
        end = time.monotonic() + DNS_TIMEOUT
        yes = silent = 0
        while yes < 6 and time.monotonic() < end:
            found = await asyncio.get_running_loop().run_in_executor(None, _in_dns, name)
            if found is None:
                silent += 1
                if silent == 4:  # direct DNS seems to be blocked on this network; 8 seconds have passed by now
                    return
            else:
                silent = 0
                yes = yes + 1 if found else 0
            await asyncio.sleep(0.5)


def _in_dns(name):
    """Does the name server of trycloudflare.com have an IPv4 address for this name? None: it didn't answer."""
    labels = b"".join(bytes([len(x)]) + x.encode() for x in name.split("."))
    query = struct.pack(">6H", 1, 0, 1, 0, 0, 0) + labels + b"\0" + struct.pack(">2H", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.5)
            s.sendto(query, (NAME_SERVER, 53))
            reply = s.recv(1500)
        return len(reply) >= 12 and struct.unpack(">H", reply[6:8])[0] > 0  # number of answers
    except OSError:
        return None
