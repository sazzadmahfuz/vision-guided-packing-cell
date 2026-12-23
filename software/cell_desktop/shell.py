"""What the desktop window does around the console's own parts: start them behind the splash, show the console,
refuse to close during a run, stop them after the window closed.

No pywebview import here. window.py hands in the real window objects; the tests hand in stand-ins.
"""

from __future__ import annotations

import json
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .backend import PortTaken, StartError
from .closing import close_refusal
from .version import APP_NAME, VERSION

MAIN, VIEWER = "main", "viewer"
VIEWER_PATH = "?viewer=1#/show"  # the projector window of the console (web/js/app.js, show.js)
START_WAIT_S = 20.0  # after the window closed: how long the start in the background may still take


@dataclass
class StartPlan:
    config_path: Path | None  # None: cell_live's own live_config.json
    host: str = "127.0.0.1"
    port: int | None = None
    error: str = ""  # why nothing can start (the settings cannot be read): shown in the window
    log_path: Path | None = None
    root: Path | None = None  # where settings, calibrations, models and logs are read (paths.chosen_root)
    root_kind: str = ""  # "project folder" or "own copy"


class JsApi:
    """What the page may ask of the program: window.pywebview.api.<name>(). One object per window."""

    def __init__(self, shell: "Shell", window_name: str = MAIN) -> None:
        self._shell, self._window_name = shell, window_name  # underscore: not offered to the page

    def app_info(self) -> dict[str, Any]:
        plan = self._shell.plan
        return {"name": APP_NAME, "version": VERSION, "desktop": True,
                "root": str(plan.root) if plan.root is not None else "", "root_kind": plan.root_kind}

    def open_viewer(self) -> dict[str, Any]:
        return self._shell.open_viewer()

    def toggle_fullscreen(self) -> dict[str, Any]:
        return self._shell.toggle_fullscreen(self._window_name)


class Shell:
    def __init__(self, plan: StartPlan, make_backend: Callable[[int], Any],
                 show_message: Callable[[str, str], None] | None = None,
                 rechoose: Callable[[], Any] | None = None) -> None:
        self.plan = plan
        self.make_backend = make_backend  # (port) -> Backend, not yet prepared
        self.show_message = show_message or (lambda text, kind: print(f"[{APP_NAME}] {kind}: {text}", flush=True))
        self.rechoose = rechoose  # () -> ports.PortChoice, when the port was taken in the last moment
        self.make_viewer: Callable[[str, JsApi], Any] | None = None  # set by window.py
        self.window: Any = None  # set by window.py
        self.viewer: Any = None
        self.backend: Any = None
        self.port = plan.port
        self.failed = ""
        self._closing = threading.Event()
        self._start_began = threading.Event()
        self._start_ended = threading.Event()
        self._lock = threading.Lock()

    # ---- start (in a thread of its own, once the window shows the splash) ----
    def start(self) -> None:
        self._start_began.set()
        try:
            self._start()
        except Exception as error:  # a fault in the console's parts is shown, never a vanished window
            traceback.print_exc()
            self._fail(f"{type(error).__name__}: {error}")
        finally:
            self._start_ended.set()

    def _start(self) -> None:
        self._splash("setVersion", f"{APP_NAME} {VERSION}")
        if self.plan.error:
            self._fail(self.plan.error)
            return
        self._splash("setStatus", "Reading the settings and building the checks ...")
        backend = self._prepared()
        if backend is None:
            return
        with self._lock:
            if self._closing.is_set():  # the window was closed meanwhile: nothing is started
                backend.close()
                return
            self.backend = backend
        self._splash("setStatus", "Starting the checks and the camera ...")
        backend.start()
        if not self._closing.is_set():
            self.window.load_url(self.url())

    def _prepared(self) -> Any:
        for attempt in (1, 2):
            backend = self.make_backend(self.port)
            try:
                backend.prepare()
                return backend
            except PortTaken as error:
                choice = self.rechoose() if (attempt == 1 and self.rechoose is not None) else None
                if choice is None or not choice.may_start:
                    self._fail(choice.words() if choice is not None else str(error))
                    return None
                print(f"[{APP_NAME}] {error}; {choice.words()}", flush=True)
                self.port = choice.port
            except StartError as error:
                self._fail(str(error))
                return None
        return None

    def url(self, tail: str = "") -> str:
        return f"http://127.0.0.1:{self.port}/{tail}"

    def _splash(self, function: str, text: str) -> None:
        try:
            self.window.evaluate_js(f"{function}({json.dumps(text)})")
        except Exception as error:  # the window is gone: the words are in the log
            print(f"[{APP_NAME}] splash {function} not shown ({type(error).__name__}): {text}", flush=True)

    def _fail(self, words: str) -> None:
        self.failed = words
        print(f"[{APP_NAME}] could not start: {words}", flush=True)
        places = [f"Settings file: {self.plan.config_path}" if self.plan.config_path else "",
                  f"Log file: {self.plan.log_path}" if self.plan.log_path else ""]
        self._splash("setError", "\n\n".join([words, "\n".join(place for place in places if place)]).strip())

    # ---- the page's requests ----
    def open_viewer(self) -> dict[str, Any]:
        with self._lock:
            if self.backend is None or not self.backend.serving or self.make_viewer is None:
                return {"opened": False, "reason": "the console is not running"}
            if self.viewer is not None:
                viewer, new = self.viewer, False
            else:
                viewer = self.viewer = self.make_viewer(self.url(VIEWER_PATH), JsApi(self, VIEWER))
                new = True
        if new:
            viewer.events.closed += self._viewer_closed
        else:
            viewer.restore()
            viewer.show()
        return {"opened": True, "new": new}

    def _viewer_closed(self) -> None:
        self.viewer = None

    def toggle_fullscreen(self, window_name: str = MAIN) -> dict[str, Any]:
        window = self.viewer if window_name == VIEWER else self.window
        if window is None:
            return {"ok": False}
        window.toggle_fullscreen()
        return {"ok": True}

    # ---- closing ----
    def on_closing(self) -> bool:
        """The main window is asked to close. False keeps it open; no way round it is offered."""
        refusal = close_refusal(self.backend.app if self.backend is not None else None)
        if refusal:
            print(f"[{APP_NAME}] closing refused: {refusal.splitlines()[0]}", flush=True)
            self.show_message(refusal, "warning")
            return False
        self._closing.set()
        return True

    def on_closed(self) -> None:
        """The main window is gone: the viewer goes with it."""
        self._closing.set()
        viewer = self.viewer
        if viewer is not None:
            try:
                viewer.destroy()
            except Exception as error:
                print(f"[{APP_NAME}] viewer window not closed ({type(error).__name__}: {error})", flush=True)

    def finish(self, wait_s: float = START_WAIT_S) -> None:
        """After the window loop ended: stop the console's parts and close the port."""
        self._closing.set()
        if self._start_began.is_set():
            self._start_ended.wait(wait_s)
        with self._lock:
            backend = self.backend
        if backend is not None:
            backend.close()

    def exit_code(self) -> int:
        return 1 if self.failed else 0
