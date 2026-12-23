"""Screenshots of the operator console with fixed test data (tools/console_fakes.py), for the notebook and the plan.

    python -m tools.console_screens --out DIR [--screens show,vision,overview] [--settle-s 4] [--camera realsense]
                                    [--window 1280,720] [--viewer] [--tag WORD]

Runs on this laptop only: the console is served on a free 127.0.0.1 port in a thread of this process, with fixed
checks, a fixed run, fixed vision and fixed depth heights. No robot, camera or network device is touched. Each screen
is taken by headless Edge (or Chrome). Every file name says TEST_FAKES, because the pictures do not show the cell.

Why the page wrapper: the console keeps /api/stream open, and headless Edge takes the picture at the page's load
event, which comes before the API replies. This tool's own server (not cell_live's) adds one hidden picture to the
HTML of GET / whose reply waits settle_s, so the load event and the screenshot come after the API replies. The same
wrapper puts TEST DATA in place of the HARDWARE badge, so a cropped or pasted picture still says it is not the cell.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import re
import subprocess
import sys
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cell_live.server import WEB_DIR, make_handler

from .console_fakes import fixed_depth_heights, screen_context
from .console_fakes_v2 import v2_screen_context

SCREENS = ("show", "vision", "overview", "cell")
# In place of the HARDWARE badge of index.html, in this tool's reply only. About as wide as HARDWARE: a longer text
# pushes the top bar, and the clock then covers the links (tried 29 Nov with "TEST DATA, not the cell" at 1280 px).
TEST_BADGE = "TEST DATA"
BROWSERS = (Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
            Path("C:/Program Files/Google/Chrome/Application/chrome.exe"))
SETTLE_PATH = "/__screens_settle.gif"
SETTLE_S = 4.0  # SETTING: wait of the hidden picture, so every API reply of the page has arrived before the picture
TIMEOUT_MARGIN_S = 8.0  # SETTING: the browser's hard stop (--timeout) is settle_s plus this
BROWSER_LIMIT_S = 60.0  # SETTING: the subprocess is killed after this
WINDOW_PX = (1280, 720)  # SETTING: browser window width, height (the default of --window)
QUEUE_LENGTH = 64  # SETTING: waiting connections the server keeps (Windows refuses the rest; the browser opens many at once)
NEEDED_PATHS = ("/web/js/app.js", "/web/css/theme.css", "/api/components", "/api/run")  # a page that asked for all of these loaded
ATTEMPTS = 2  # SETTING: tries per screen when the page did not ask for every needed path
BLANK_GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")


def screen_file_name(screen: str, day: datetime.date | None = None, tag: str = "") -> str:
    """console_<screen>_TEST_FAKES_not_the_cell_<day><month>.png, e.g. console_show_TEST_FAKES_not_the_cell_29nov.png.
    A tag comes after the screen: console_show_viewer_TEST_FAKES_not_the_cell_30nov.png."""
    day = day or datetime.date.today()
    name = f"{screen}_{tag}" if tag else screen
    return f"console_{name}_TEST_FAKES_not_the_cell_{day.day}{day.strftime('%b').lower()}.png"


def wrap_page(html: bytes, settle_path: str = SETTLE_PATH) -> bytes:
    """The console's HTML with TEST DATA in place of the HARDWARE badge and title, and one hidden picture whose reply
    is delayed: the load event waits for it. index.html itself is not changed."""
    html = html.replace(b">HARDWARE</span>", f">{TEST_BADGE}</span>".encode("utf-8"))
    html = html.replace(b"(HARDWARE)</title>", b"(TEST DATA)</title>")
    tag = f'<img src="{settle_path}" alt="" hidden width="1" height="1">'.encode("utf-8")
    marker = b"</body>"
    at = html.rfind(marker)
    return html + tag if at < 0 else html[:at] + tag + b"\n" + html[at:]


def make_screens_handler(context: Any, settle_s: float = SETTLE_S) -> type:
    """cell_live's handler, with GET / wrapped and the delayed settle picture. Used by this tool's server only."""
    base = make_handler(context)

    class ScreensHandler(base):  # type: ignore[misc, valid-type]
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            self.server.seen_paths.add(path)
            if path == SETTLE_PATH:
                time.sleep(settle_s)
                self._send_bytes(BLANK_GIF, "image/gif")
            elif path == "/":
                self._send_bytes(wrap_page((WEB_DIR / "index.html").read_bytes()), "text/html; charset=utf-8")
            else:
                super().do_GET()

        def _send_bytes(self, payload: bytes, mime: str) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    return ScreensHandler


class ScreensServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = QUEUE_LENGTH

    def __init__(self, handler: type) -> None:
        super().__init__(("127.0.0.1", 0), handler)
        self.seen_paths: set[str] = set()  # every GET path since the last clear, to tell a page that loaded

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A browser that closes after its picture drops the replies still on their way: not worth a traceback."""
        if not isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            super().handle_error(request, client_address)


def start_server(context: Any, settle_s: float = SETTLE_S) -> ScreensServer:
    server = ScreensServer(make_screens_handler(context, settle_s))
    threading.Thread(target=server.serve_forever, name="console-screens", daemon=True).start()
    return server


def find_browser(candidates: tuple[Path, ...] = BROWSERS) -> Path | None:
    return next((path for path in candidates if path.is_file()), None)


def browser_command(browser: Path, url: str, out_file: Path, profile: str, timeout_ms: int,
                    window_px: tuple[int, int] = WINDOW_PX) -> list[str]:
    width_px, height_px = window_px
    return [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
            f"--window-size={width_px},{height_px}", f"--timeout={timeout_ms}", f"--screenshot={out_file}",
            f"--user-data-dir={profile}", url]


def take_screen(browser: Path, url: str, out_file: Path, settle_s: float, window_px: tuple[int, int] = WINDOW_PX) -> str:
    """'' when the picture was written, else what went wrong."""
    out_file.unlink(missing_ok=True)
    timeout_ms = int((settle_s + TIMEOUT_MARGIN_S) * 1000)
    with tempfile.TemporaryDirectory(prefix="console-screens-profile-", ignore_cleanup_errors=True) as profile:
        try:
            done = subprocess.run(browser_command(browser, url, out_file, profile, timeout_ms, window_px),
                                  capture_output=True, text=True, timeout=BROWSER_LIMIT_S)
        except subprocess.TimeoutExpired:
            return f"the browser did not finish within {BROWSER_LIMIT_S:g} s"
    if not out_file.is_file() or out_file.stat().st_size == 0:
        return f"no picture written (browser exit code {done.returncode}): {done.stderr.strip()[-300:]}"
    return ""


def take_checked_screen(server: ScreensServer, browser: Path, url: str, out_file: Path, settle_s: float,
                        window_px: tuple[int, int]) -> str:
    """take_screen, tried again when the page did not ask for the script, the styles and the API replies."""
    problem = ""
    for attempt in range(ATTEMPTS):
        server.seen_paths.clear()
        problem = take_screen(browser, url, out_file, settle_s, window_px)
        missing = [path for path in NEEDED_PATHS if path not in server.seen_paths]
        if not problem and missing:
            problem = f"the page never asked for {', '.join(missing)}: the picture would show a page that did not load"
        if not problem:
            return ""
        print(f"try {attempt + 1} of {ATTEMPTS} failed for {url}: {problem}", file=sys.stderr)
    out_file.unlink(missing_ok=True)
    return problem


def window_size(text: str) -> tuple[int, int]:
    width_px, height_px = (int(part) for part in text.split(","))
    return width_px, height_px


MAX_SETTLE_S = BROWSER_LIMIT_S - TIMEOUT_MARGIN_S  # a longer wait would be killed with the browser


def settle_seconds(text: str) -> float:
    """--settle-s from 0 to MAX_SETTLE_S s. A negative wait would fail in the server thread, and the picture would be
    taken at an early load event: the unknown state this tool exists to avoid."""
    value = float(text)
    if not 0.0 <= value <= MAX_SETTLE_S:  # also refuses nan
        raise argparse.ArgumentTypeError(f"--settle-s must be from 0 to {MAX_SETTLE_S:g} s, not {text}")
    return value


def file_tag(text: str) -> str:
    """--tag: a short word, so the picture stays in --out. Empty means no tag."""
    if not re.fullmatch(r"[A-Za-z0-9_]{0,20}", text):
        raise argparse.ArgumentTypeError(f"--tag must be one word of at most 20 letters, digits or _, not {text!r}")
    return text


def screen_url(base: str, screen: str, viewer: bool = False) -> str:
    """The page of one screen; viewer=True opens it as the projector window does (?viewer=1, no Run or Settings)."""
    return f"{base}/{'?viewer=1' if viewer else ''}#/{screen}"


def depth_patch(camera_kind: str) -> contextlib.AbstractContextManager[None]:
    """The fixed depth heights with camera.kind = realsense; with usb there is no depth, so nothing is patched."""
    return fixed_depth_heights() if camera_kind == "realsense" else contextlib.nullcontext()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tools.console_screens", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="folder for the PNG files (outside the repository)")
    parser.add_argument("--screens", default=",".join(SCREENS), help=f"comma list of screens, from {', '.join(SCREENS)}")
    parser.add_argument("--settle-s", type=settle_seconds, default=SETTLE_S, help="s the page waits for its API replies")
    parser.add_argument("--camera", choices=("realsense", "usb"), default="realsense",
                        help="camera.kind in the in-memory config: realsense shows the depth picture, usb does not")
    parser.add_argument("--window", type=window_size, default=WINDOW_PX, help="browser window WIDTH,HEIGHT in px (1280,720)")
    parser.add_argument("--viewer", action="store_true", help="open each screen with ?viewer=1, as on the projector")
    parser.add_argument("--cell", choices=("v1", "v2", "v2-test-values", "v2-run"), default="v1",
                        help="v2: the V2 rows with the settings as they are; v2-test-values: with made-up channels; "
                             "v2-run: a made-up run that waits at a step done by hand (console_fakes_v2.py)")
    parser.add_argument("--tag", type=file_tag, default="", help="a word after the screen in the file names, e.g. viewer")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    screens = [name.strip() for name in args.screens.split(",") if name.strip()]
    unknown = [name for name in screens if name not in SCREENS]
    if unknown or not screens:
        print(f"unknown screen(s) {unknown}: choose from {', '.join(SCREENS)}", file=sys.stderr)
        return 2
    browser = find_browser()
    if browser is None:
        print("no browser found: neither Edge nor Chrome is installed at " + " or ".join(map(str, BROWSERS)), file=sys.stderr)
        return 3
    args.out.mkdir(parents=True, exist_ok=True)
    failures = 0
    with tempfile.TemporaryDirectory(prefix="console-screens-log-") as log_folder, depth_patch(args.camera):
        context = (screen_context(Path(log_folder), args.camera) if args.cell == "v1"
                   else v2_screen_context(Path(log_folder), args.camera, args.cell == "v2-test-values", args.cell == "v2-run"))
        context.poller.start()  # fixed results, checked again on their real intervals so no lamp goes old
        server = start_server(context, args.settle_s)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            for screen in screens:
                out_file = (args.out / screen_file_name(screen, tag=args.tag)).resolve()
                url = screen_url(base, screen, args.viewer)
                problem = take_checked_screen(server, browser, url, out_file, args.settle_s, args.window)
                failures += bool(problem)
                print(f"{screen}: {problem}" if problem else f"{screen}: {out_file}")
        finally:
            server.shutdown()
            server.server_close()
            context.poller.stop()
    print("FIXED TEST DATA, not the cell: every picture shows tools/console_fakes.py, not a robot or a camera.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
