"""The native window: pywebview on WebView2 (edgechromium). The only file that needs pywebview, imported when
the window is really opened, so everything else can be tested without it.
"""

from __future__ import annotations

from typing import Any

from . import native, paths
from .shell import MAIN, JsApi, Shell
from .version import APP_NAME

VIEWER_TITLE = f"{APP_NAME} viewer"
VIEWER_SIZE_PX = (1280, 760)
VIEWER_MIN_SIZE_PX = (800, 500)
PYWEBVIEW_MISSING_TEXT = (
    "The window library pywebview is not installed in this Python ({error}).\n\n"
    "From software/ run:  installer\\.venv\\Scripts\\python.exe -m cell_desktop\n"
    "(python installer/build.py --only venv creates that environment).")


def owner_hwnd(shell: Shell) -> int:
    """The main window's handle for a message box that belongs to it; 0 when it cannot be told."""
    try:
        return int(shell.window.native.Handle.ToInt64())
    except Exception:
        return 0


def run(shell: Shell, debug: bool = False) -> None:
    """Open the main window on the splash and run the window loop until the window is closed.
    Must be called from the main thread. Raises ImportError when pywebview is missing."""
    import webview  # lazy: see the module text

    work_area = native.work_area_px()
    plan = native.window_plan(*work_area)
    viewer_plan = native.window_plan(*work_area, preferred=VIEWER_SIZE_PX, minimum=VIEWER_MIN_SIZE_PX)

    def make_viewer(url: str, api: JsApi) -> Any:
        return webview.create_window(VIEWER_TITLE, url=url, js_api=api, width=viewer_plan.width_px,
                                     height=viewer_plan.height_px, min_size=VIEWER_MIN_SIZE_PX,
                                     maximized=viewer_plan.maximized, background_color=native.BACKGROUND, text_select=True)

    shell.make_viewer = make_viewer
    shell.show_message = lambda text, kind: native.message_box(text, kind, owner_hwnd=owner_hwnd(shell))
    shell.window = webview.create_window(
        APP_NAME, url=paths.splash_file().as_uri(), js_api=JsApi(shell, MAIN), width=plan.width_px,
        height=plan.height_px, min_size=native.MIN_SIZE_PX, maximized=plan.maximized,
        background_color=native.BACKGROUND, text_select=True)
    shell.window.events.closing += shell.on_closing
    shell.window.events.closed += shell.on_closed

    storage = paths.webview_storage_dir()
    try:
        storage.mkdir(parents=True, exist_ok=True)
        keep = {"private_mode": False, "storage_path": str(storage)}  # the page's chosen theme is remembered
    except OSError as error:
        print(f"[{APP_NAME}] {storage} cannot be written ({error}): the page's choices are not remembered", flush=True)
        keep = {"private_mode": True}
    print(f"[{APP_NAME}] window {plan.width_px} x {plan.height_px} px{', maximised' if plan.maximized else ''} "
          f"(work area {work_area[0]} x {work_area[1]} px), WebView2 {native.webview2_version() or '?'}", flush=True)
    webview.start(shell.start, gui="edgechromium", debug=debug, icon=str(paths.icon_file()), **keep)
