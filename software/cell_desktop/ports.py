"""Which port the console's server takes, and whether another console of the cell already runs.

Only one console may run: two of them take each other's robot connections away (10 Dec 2026, 15:11: every start
was refused with 'the robot closed port 29999'). So when the configured port is taken, the program on it is asked
GET /api/run, and there are three outcomes:
  a console answers JSON with a "state"                              -> this program does not start
  a definite other answer (another HTTP reply, an HTTP error status,
  no HTTP at all, the connection reset or refused right away)        -> not a console: a free port is taken instead
  nothing definite within the time limit, asked twice                -> it may be a busy or hanging console: this
                                                                        program does not start
Standard library only; nothing here is ever sent to a robot, and the only request is that one GET.
"""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

LOOPBACK = "127.0.0.1"
# Longer than Windows takes to report a refused connection on this PC (measured 13 Dec 2026: 2.05 s for a port
# nobody listens on), so that "refused" is told apart from "no answer".
CONSOLE_ANSWER_TIMEOUT_S = 3.0
ASK_TRIES = 2  # a program that does not answer is asked this often before the start is refused
CONSOLE, NOT_A_CONSOLE, SILENT = "console", "not a console", "no answer"  # who holds the port
CONFIGURED, MOVED, OTHER_CONSOLE, NO_ANSWER = "configured", "moved", "other_console", "no_answer"

OTHER_CONSOLE_TEXT = (
    "A console of the cell is already running on this PC (port {port}).\n\n"
    "Only one console may run: two of them would both talk to the robots and take each other's "
    "connections away.\n\nUse the console that is running, or stop it first and start CrossPoint again.")
NO_ANSWER_TEXT = (
    "Port {port} is held by a program that does not answer. If it is a console of the cell (CrossPoint or "
    "python -m cell_live), stop it first. CrossPoint did not start, so that two consoles never talk to the "
    "robots at the same time.")


@dataclass(frozen=True)
class PortChoice:
    port: int | None  # None: do not start
    reason: str  # CONFIGURED, MOVED (held by something that is not a console), OTHER_CONSOLE or NO_ANSWER
    asked_port: int

    @property
    def may_start(self) -> bool:
        return self.port is not None

    def words(self) -> str:
        if self.reason == OTHER_CONSOLE:
            return OTHER_CONSOLE_TEXT.format(port=self.asked_port)
        if self.reason == NO_ANSWER:
            return NO_ANSWER_TEXT.format(port=self.asked_port)
        if self.reason == MOVED:
            return f"port {self.asked_port} is held by another program (not a console): using port {self.port}"
        return f"port {self.port}"


def port_is_free(host: str, port: int) -> bool:
    """Can the console's server bind here? Tried the way that server binds: without address reuse, so a port
    another program listens on is never shared (cell_live.server.OneConsoleServer)."""
    try:
        with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
    except OSError:
        return False
    return True


def free_port(host: str = LOOPBACK) -> int:
    """A port the system hands out as free right now."""
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((host, 0))
        return int(probe.getsockname()[1])


def fetch(url: str, timeout_s: float) -> bytes:
    """One GET, never through a proxy (the address is this PC)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout_s) as reply:
        return reply.read(1_000_000)


def _timed_out(error: BaseException) -> bool:
    reason = getattr(error, "reason", None)  # URLError wraps what the socket raised
    return isinstance(error, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(reason or "")


def who_holds(port: int, timeout_s: float = CONSOLE_ANSWER_TIMEOUT_S,
              get: Callable[[str, float], bytes] = fetch) -> str:
    """CONSOLE, NOT_A_CONSOLE or SILENT for the program on this port of this PC (one GET /api/run)."""
    try:
        body = get(f"http://{LOOPBACK}:{port}/api/run", timeout_s)
    except urllib.error.HTTPError:
        return NOT_A_CONSOLE  # an HTTP reply, but a refusal: a console knows this route
    except (OSError, http.client.HTTPException) as error:  # URLError, timeouts and resets are all OSError
        return SILENT if _timed_out(error) else NOT_A_CONSOLE
    try:
        answer = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return NOT_A_CONSOLE
    return CONSOLE if isinstance(answer, dict) and "state" in answer else NOT_A_CONSOLE


def is_console(port: int, timeout_s: float = CONSOLE_ANSWER_TIMEOUT_S,
               get: Callable[[str, float], bytes] = fetch) -> bool:
    """Does a console of the cell answer on this port? GET /api/run gives JSON with a "state" there."""
    return who_holds(port, timeout_s, get) == CONSOLE


def choose_port(host: str, configured_port: int, is_free: Callable[[str, int], bool] = port_is_free,
                holder: Callable[[int], str] = who_holds, pick_free: Callable[[str], int] = free_port,
                tries: int = ASK_TRIES) -> PortChoice:
    for _ in range(max(tries, 1)):
        if is_free(host, configured_port):
            return PortChoice(configured_port, CONFIGURED, configured_port)
        answer = holder(configured_port)
        if answer == CONSOLE:
            return PortChoice(None, OTHER_CONSOLE, configured_port)
        if answer == NOT_A_CONSOLE:
            return PortChoice(pick_free(host), MOVED, configured_port)
    return PortChoice(None, NO_ANSWER, configured_port)  # not knowing is no reason to risk two consoles
