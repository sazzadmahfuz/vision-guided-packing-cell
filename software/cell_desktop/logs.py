"""stdout and stderr go to a log file: a windowed program has no console, and cell_live prints.

One file per start, <root>/testing/desktop_logs/crosspoint_YYYYMMDD_HHMMSS_<process>.log; the newest KEEP_LOGS are
kept. Every line of the file begins with its time of day (cell_live's own lines carry none).
When that folder cannot be written the log goes to the user's own folder instead. Standard library only.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import time
from pathlib import Path
from typing import Any, TextIO

KEEP_LOGS = 30
LOG_PREFIX = "crosspoint_"


def log_name(now: time.struct_time | None = None, process_id: int | None = None) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S", now or time.localtime())
    return f"{LOG_PREFIX}{stamp}_{os.getpid() if process_id is None else process_id}.log"


def prune(folder: Path, keep: int = KEEP_LOGS) -> list[Path]:
    """Delete all but the newest `keep` log files of this program; other files are left alone."""
    logs = sorted(folder.glob(f"{LOG_PREFIX}*.log"), key=lambda path: path.name, reverse=True)
    removed = []
    for old in logs[max(keep, 0):]:
        try:
            old.unlink()
            removed.append(old)
        except OSError:
            pass  # still open in another program: tried again at the next start
    return removed


def time_of_day() -> str:
    return time.strftime("%H:%M:%S")


class Tee:
    """Writes to the log file and, when the program was started from a terminal, to that terminal too."""

    def __init__(self, log_stream: TextIO, console_stream: Any = None, clock: Any = None) -> None:
        self.log_stream, self.console_stream = log_stream, console_stream
        self.encoding = "utf-8"
        self.clock = clock  # gives the time of day as text; None: the file's lines carry no time
        self._line_begins = True

    def _with_times(self, text: str) -> str:
        if self.clock is None or not text:
            return text
        stamp, pieces = self.clock() + " ", text.split("\n")
        lines = [(stamp if (index or self._line_begins) and (piece or index < len(pieces) - 1) else "") + piece
                 for index, piece in enumerate(pieces)]
        self._line_begins = text.endswith("\n")
        return "\n".join(lines)

    def write(self, text: str) -> int:
        self.log_stream.write(self._with_times(text))
        if self.console_stream is not None:
            try:
                self.console_stream.write(text)
            except (OSError, ValueError, UnicodeError):
                self.console_stream = None  # the terminal is gone: the file is enough
        return len(text)

    def flush(self) -> None:
        self.log_stream.flush()
        if self.console_stream is not None:
            try:
                self.console_stream.flush()
            except (OSError, ValueError):
                self.console_stream = None

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return self.log_stream.fileno()


def open_log(folder: Path, fallback_folder: Path | None = None) -> tuple[Path, TextIO]:
    """A new, line-buffered log file in `folder`, or in `fallback_folder` when the first cannot be written."""
    last_error: OSError | None = None
    for place in (folder, fallback_folder):
        if place is None:
            continue
        try:
            place.mkdir(parents=True, exist_ok=True)
            path = place / log_name()
            stream = open(path, "w", encoding="utf-8", errors="replace", buffering=1)
        except OSError as error:
            last_error = error
            continue
        prune(place)
        return path, stream
    raise OSError(f"no log file can be written ({last_error})")


def start(folder: Path, fallback_folder: Path | None = None, to_terminal: bool = True) -> Path | None:
    """Send stdout and stderr to a new log file and return its path; None when no file could be opened
    (then both go nowhere, so that a print never stops the program)."""
    try:
        path, stream = open_log(folder, fallback_folder)
    except OSError:
        if sys.stdout is None or sys.stderr is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
        return None
    sys.stdout = Tee(stream, sys.__stdout__ if to_terminal else None, clock=time_of_day)
    sys.stderr = Tee(stream, sys.__stderr__ if to_terminal else None, clock=time_of_day)
    try:
        faulthandler.enable(stream)  # a crash inside a native library leaves its trace in the file
    except (OSError, ValueError, RuntimeError):
        pass
    return path
