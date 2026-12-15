# SPDX-License-Identifier: GPL-2.0-or-later
"""Serve one private loopback manifest to a disposable profile or manual Safari."""

from collections import Counter
from contextlib import contextmanager
import errno
import http.server
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import threading
import time

if __package__:
    from . import live_rss
else:
    import live_rss


class WorkerOOM(RuntimeError):
    """Only the explicit Emscripten out-of-memory diagnostic permits a larger retry."""

    def __init__(self, message, measurements):
        super().__init__(message)
        self.measurements = measurements


def check_error(name, data):
    if not data.get("error"):
        return
    if "Aborted(OOM)" in data["error"] and "abortOnCannotGrowMemory" in data.get("stack", "") + data["error"]:
        raise WorkerOOM("Fixed survey limit exhausted", data.get("process_rss"))
    raise RuntimeError(f"{name} worker failure {data['error']} {data.get('stack', '')}")


SCRIPTS = Path(__file__).with_name("browser")
CACHE_HINT = ("Private browsing or browser policy may isolate Cache Storage between Workers. "
              "If this fails in Safari, retry in a separate regular window with a new --output directory. "
              "Keep privacy settings unchanged.")


def safari_version():
    if sys.platform != "darwin":
        raise ValueError("Manual Safari requires macOS")
    with Path("/Applications/Safari.app/Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if info.get("CFBundleIdentifier") != "com.apple.Safari":
        raise ValueError("Expected the macOS Safari application")
    return "Safari " + info["CFBundleShortVersionString"] + " (manual)"


def safari_agent(agent):
    """Catch accidental use of another browser. The operator identifies Safari."""
    return (agent.startswith("Mozilla/5.0 (Macintosh;") and "AppleWebKit/" in agent
            and re.search(r"\bVersion/[\d.]+ Safari/[\d.]+$", agent) is not None
            and not re.search(r"Chrome|Chromium|CriOS|Firefox|FxiOS|Edg/|OPR/|Mobile/", agent))


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def route(self):
        if (self.headers.get("Host") == self.server.address and
                (not self.server.manual or safari_agent(self.headers.get("User-Agent", ""))) and
                self.path.startswith(self.server.prefix)):
            return self.path[len(self.server.prefix):]
        return None

    def do_GET(self):
        name = self.route()
        if name not in self.server.resources:
            self.send_error(404)
            return
        data = self.server.resources[name]
        mime = {"": "text/html", "client.js": "text/javascript", "worker.js": "text/javascript",
                "config.json": "application/json"}.get(name, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; "
                         "worker-src 'self'; connect-src 'self'")
        self.end_headers()
        self.server.counts[name] += 1
        if name == "config.json":
            self.server.config_sent = time.monotonic()
        self.wfile.write(data)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            self.send_error(400)
            return
        if (self.route() != "result" or self.headers.get("Origin") != "http://" + self.server.address
                or self.server.done.is_set() or not 0 < length <= 512 * 1024):
            self.send_error(400)
            return
        self.server.result = self.rfile.read(length)
        self.send_response(204)
        self.end_headers()
        self.server.done.set()


def resources(assets, config):
    scripts = {name: (SCRIPTS / name).read_bytes() for name in ("client.js", "worker.js")}
    return {"": b'<!doctype html><meta charset="utf-8"><title>NovaTeX</title>'
                b'<body>Checking the local NovaTeX fixture...<script src="client.js"></script>',
            **scripts, "config.json": json.dumps(config).encode(), **assets}


def start(name, binary, url, profile, log):
    env = dict(os.environ, HOME=str(profile), XDG_CACHE_HOME=str(profile / "cache"),
               XDG_CONFIG_HOME=str(profile / "config"), TMPDIR=str(profile))
    if name == "firefox":
        flags = ["--headless", "--no-remote", "--profile", str(profile)]
        (profile / "user.js").write_text(
            'user_pref("datareporting.healthreport.uploadEnabled", false);' + "\n"
            'user_pref("toolkit.telemetry.enabled", false);' + "\n"
            'user_pref("app.update.auto", false);' + "\n"
            'user_pref("network.captive-portal-service.enabled", false);' + "\n")
    elif name == "chromium":
        flags = ["--headless", "--no-first-run", "--disable-default-apps", "--disable-extensions",
                 "--disable-background-networking", "--disable-sync", "--disable-component-update",
                 "--user-data-dir=" + str(profile)]
    else:
        raise ValueError("Unsupported browser")
    return subprocess.Popen([binary, *flags, url], cwd=profile, env=env, stdin=subprocess.DEVNULL,
                            stdout=log, stderr=log)


@contextmanager
def disposable_profile(manual):
    if manual:
        yield None
        return
    profile = tempfile.TemporaryDirectory(prefix="nv13-")
    try:
        yield Path(profile.name)
    finally:
        # Chromium helper processes may finish writing after the main process
        # has exited. Close the server first. Never silently ignore debris.
        for attempt in range(6):
            try:
                profile.cleanup()
                break
            except OSError as error:
                if error.errno not in (errno.ENOTEMPTY, errno.EBUSY) or attempt == 5:
                    raise
                time.sleep(.1 * (attempt + 1))


def drive(server, url, folder, name, binary, monitor, profile=None, *, session_timeout=None):
    if server.manual:
        print("Open this local URL once in a separate regular Safari window. "
              "A temporary regular profile is also suitable. Close the tab after the report is sent.",
              url, sep="\n", flush=True)
        print("This check requires cross-Worker cache sharing.", CACHE_HINT, flush=True)
        if not server.done.wait(session_timeout or 600):
            raise RuntimeError("Manual Safari timed out")
        return
    with (folder / "browser.log").open("wb") as log:
        with start(name, binary, url, profile, log) as process:
            default = 360 if "XITSMath-Regular.otf" in server.resources else 180
            deadline = time.monotonic() + (session_timeout or default)
            try:
                while not server.done.wait(.2):
                    monitor.sample(process)
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(f"{name} stopped or timed out, requests {server.counts}")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)


def exercise(folder, name, binary, content, *, session_timeout=None):
    with disposable_profile(name == "safari") as profile, \
            http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.manual = name == "safari"
        server.prefix = "/" + os.urandom(16).hex() + "/"
        server.address = f"127.0.0.1:{server.server_port}"
        server.resources = content
        server.counts = Counter()
        server.done = threading.Event()
        url = "http://" + server.address + server.prefix
        monitor = live_rss.Monitor()
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            drive(server, url, folder, name, binary, monitor, profile, session_timeout=session_timeout)
        finally:
            server.shutdown()
            thread.join()
    data = json.loads(server.result)
    data["process_rss"] = monitor.report()
    if hasattr(server, "config_sent"):
        data["process_rss"]["config_ms"] = (server.config_sent - monitor.start) * 1000
    if server.manual:
        data["process_rss"].update(status="unsupported", scope="manually opened Safari")
    check_error(name, data)
    data["requests"] = dict(server.counts)
    return data
