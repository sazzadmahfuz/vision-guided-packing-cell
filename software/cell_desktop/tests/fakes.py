"""Stand-ins for the window, the console's parts and small servers. Standard library only; no robot, no camera,
and never the console's own port: every server here takes a port the system hands out."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace


class FakeEvent:
    """`events.closing += handler`, as the window library offers it."""

    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self):
        return [handler() for handler in self.handlers]


class FakeWindow:
    def __init__(self, fail_js=False):
        self.scripts, self.urls, self.calls = [], [], []
        self.fail_js = fail_js
        self.events = SimpleNamespace(closing=FakeEvent(), closed=FakeEvent())

    def evaluate_js(self, script):
        if self.fail_js:
            raise RuntimeError("the window is gone")
        self.scripts.append(script)

    def load_url(self, url):
        self.urls.append(url)

    def toggle_fullscreen(self):
        self.calls.append("toggle_fullscreen")

    def restore(self):
        self.calls.append("restore")

    def show(self):
        self.calls.append("show")

    def destroy(self):
        self.calls.append("destroy")

    def said(self, function):
        """The texts handed to one of the splash's functions, in order."""
        prefix = function + "("
        return [json.loads(script[len(prefix):-1]) for script in self.scripts if script.startswith(prefix)]


class FakeRun:
    def __init__(self, active=False, state="IDLE", starting=False):
        self.active, self.state, self.starting = active, state, starting
        self.stopped = False

    def status(self):
        return {"state": self.state}

    def stop(self):
        self.stopped = True


class FakeApp:
    """What the desktop program uses of cell_live.app.LiveApp."""

    allow_remote_control = False

    def __init__(self, run=None, log=None):
        self.run = run if run is not None else FakeRun()
        self.poller = SimpleNamespace(checks={}, snapshot=lambda: [], hub=None)
        self.calibration = SimpleNamespace(holding=False, held=None)
        self.log = log if log is not None else []

    def start(self):
        self.log.append("app.start")

    def close(self):
        self.log.append("app.close")


class FakeServer:
    def __init__(self, log):
        self.log = log
        self.serving = threading.Event()
        self._stop = threading.Event()

    def serve_forever(self):
        self.log.append("server.serve_forever")
        self.serving.set()
        self._stop.wait(10.0)

    def shutdown(self):
        self.log.append("server.shutdown")
        self._stop.set()

    def server_close(self):
        self.log.append("server.server_close")


class FakeBackend:
    """What shell.py uses of backend.Backend."""

    def __init__(self, port, prepare_error=None, app=None):
        self.port, self.prepare_error = port, prepare_error
        self.app = app if app is not None else FakeApp()
        self.calls = []
        self.serving = False

    def prepare(self):
        self.calls.append("prepare")
        if self.prepare_error is not None:
            raise self.prepare_error

    def start(self):
        self.calls.append("start")
        self.serving = True

    def close(self):
        self.calls.append("close")
        self.serving = False


def answering_server(body: bytes, content_type: str = "application/json", status: int = 200) -> ThreadingHTTPServer:
    """A small server on a port of the system's choice that answers every GET with this body. The caller
    closes it: server.shutdown(); server.server_close()."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
