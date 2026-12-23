"""Box progress of the running or last run, read from its run log (GET /api/run, the Live screen).

Standard library only. A missing, empty or unreadable log gives None, never an error.
The reply shape (the API contract, tests/test_api_contract.py):
{boxes, boxes_done, current_box, current_box_s, last_box_s, mean_box_s, box_times_s, definition}

A box ends at its result row in the log ("box N: done", "skipped by the operator", "aborted" or "fault: ...").
Every number comes from the time stamps the run wrote itself (time_s, s since the run began).
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from .run_times import read_rows

PROGRESS_KEYS = ("boxes", "boxes_done", "current_box", "current_box_s", "last_box_s", "mean_box_s", "box_times_s",
                 "definition")
DEFINITION = ("A box time runs from the start of the run (box 1) or the end of the box before it to the "
              "\"box N:\" result row in the run log, and includes waits and pauses.")
BOX_END = re.compile(r"box \d+: ")

# The one log read last: "entry" = ((path, size in bytes, mtime in ns), (box end times in s, newest time in s)).
# One slot only: the backend reads one run log at a time, and a poll of an unchanged log reads nothing.
# The entry is replaced as one tuple, so two requests at the same time never mix two versions of the log.
_last: dict[str, Any] = {}


def _log_times_s(path: Path) -> tuple[list[float], float]:
    """(time in s of each "box N:" row in log order, newest time in s). A row whose time does not parse
    (a torn last line, a broken row) is left out."""
    ends_s: list[float] = []
    newest_s = 0.0
    for row in read_rows(path)[1]:
        try:
            time_s = float(row.get("time_s") or "")
        except (TypeError, ValueError):
            continue
        if not math.isfinite(time_s):
            continue
        newest_s = max(newest_s, time_s)  # a torn time is a prefix of the real one, never larger
        if BOX_END.match(row.get("event") or ""):
            ends_s.append(time_s)
    return ends_s, newest_s


def _cached_times_s(path: Path, size_bytes: int, mtime_ns: int) -> tuple[list[float], float]:
    key = (str(path), size_bytes, mtime_ns)
    entry = _last.get("entry")
    if entry is None or entry[0] != key:
        entry = (key, _log_times_s(path))
        _last["entry"] = entry
    return entry[1]


def box_progress(status: dict[str, Any]) -> dict[str, Any] | None:
    """The progress of the run that status (run.status()) describes, or None when there is no readable log."""
    try:
        run_log = status.get("run_log")
        if not isinstance(run_log, str) or not run_log:
            return None
        path = Path(run_log)
        if not path.is_file():  # Path("") is "." (a folder)
            return None
        stat = path.stat()
        if stat.st_size == 0:
            return None
        ends_s, newest_s = _cached_times_s(path, stat.st_size, stat.st_mtime_ns)
        durations_s = [end_s - start_s for start_s, end_s in zip([0.0, *ends_s], ends_s)]
        running = not status.get("finished")
        since_s = ends_s[-1] if ends_s else 0.0
        return {
            "boxes": status.get("boxes"),
            "boxes_done": len(ends_s),
            "current_box": status.get("box") if running else None,
            "current_box_s": round(max(newest_s - since_s, 0.0), 1) if running else None,
            "last_box_s": round(durations_s[-1], 1) if durations_s else None,
            "mean_box_s": round(sum(durations_s) / len(durations_s), 1) if durations_s else None,
            "box_times_s": [round(duration_s, 1) for duration_s in durations_s],
            "definition": DEFINITION,
        }
    except Exception:  # the Live screen must never break the GET /api/run reply
        return None
