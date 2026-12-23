"""The console's own parts inside this process: the same calls as cell_live.__main__, the server in a thread.

prepare() builds the parts and opens the port; nothing talks to a robot before start(). close() is what the
console does on Ctrl+C: the Calibration screen lets go of its robot, checks, camera and run service stop, the
server closes. No window code here.
"""

from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .version import APP_NAME


class StartError(RuntimeError):
    """The console's parts did not start. The words are for the operator."""


class PortTaken(StartError):
    """The server's port was taken by another program in the last moment."""


def configured_address(config_path: str | Path | None) -> tuple[str, int]:
    """(server.host, server.port) of the settings file; None reads cell_live's own live_config.json."""
    from cell_live.live_config import LiveConfigError, load_live_config

    try:
        config = load_live_config(config_path)
        return str(config.value("server", "host")), int(config.value("server", "port"))
    except LiveConfigError as error:
        raise StartError(f"live_config.json error: {error}") from error
    except (TypeError, ValueError) as error:
        raise StartError(f"live_config.json error: server.port is not a port number ({error})") from error


class Backend:
    def __init__(self, config_path: str | Path | None, port: int, host: str = "127.0.0.1",
                 make_app: Callable[[Any], Any] | None = None, make_server: Callable[..., Any] | None = None) -> None:
        self.config_path, self.port, self.host = config_path, port, host
        self._make_app, self._make_server = make_app, make_server
        self.app: Any = None
        self.server: Any = None
        self._thread: threading.Thread | None = None
        self._app_started = False
        self._serving = False
        self._closed = False
        self._lock = threading.Lock()

    def prepare(self) -> None:
        """Build the console's parts and open the port. Raises StartError with words for the operator."""
        from cell_live.live_config import LiveConfigError

        make_app, make_server = self._make_app, self._make_server
        if make_app is None:
            from cell_live.app import LiveApp as make_app
        if make_server is None:
            from cell_live.server import make_server
        try:
            self.app = make_app(self.config_path)
        except LiveConfigError as error:
            raise StartError(f"live_config.json error: {error}") from error
        try:  # before anything of this program talks to a robot, as in cell_live.__main__
            self.server = make_server(self.app.poller, self.host, self.port, context=self.app)
        except OSError as error:
            raise PortTaken(f"port {self.port} could not be opened ({error})") from error

    def start(self) -> None:
        """Start the checks and the camera, then answer requests."""
        with self._lock:
            if self._closed:
                return
            self._app_started = True
        self.app.start()
        self._thread = threading.Thread(target=self.server.serve_forever, name="crosspoint-http", daemon=True)
        with self._lock:
            if self._closed:  # closed while the checks started: close() has stopped them, no thread is needed
                return
            self._serving = True
            self._thread.start()
        print(f"[{APP_NAME}] operator console: http://127.0.0.1:{self.port}/  (API under /api). "
              "A real run starts only through Arm + Start (safety gate).", flush=True)

    @property
    def serving(self) -> bool:
        return self._serving and not self._closed

    def close(self) -> None:
        """app.close(), server.shutdown(), server.server_close(); a second call does nothing."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            app_started, serving = self._app_started, self._serving
        began_s = time.monotonic()
        try:
            if self.app is not None and app_started:
                self.app.close()  # also lets go of a robot the Calibration screen still holds
        except Exception:
            traceback.print_exc()  # the server is closed all the same
        finally:
            if self.server is not None:
                if serving:
                    self.server.shutdown()  # waits for serve_forever, so only when that loop was started
                self.server.server_close()
        print(f"[{APP_NAME}] the console's parts are stopped and port {self.port} is closed "
              f"({time.monotonic() - began_s:.1f} s)", flush=True)
