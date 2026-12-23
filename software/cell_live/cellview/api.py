"""The two JSON routes of the Cell view. Standard library only. Read-only: no socket, no robot command.

GET /api/cell                the layout in use (setting cell.layout) and the live scene
GET /api/cell/replay/<file>  one HARDWARE RUN log of testing/live_runs as a timeline

A backend that was started without a part (no run service, no camera, no settings store) still
answers: the scene then says what cannot be known. A log name is checked as /api/logs/<file> does.
"""

from __future__ import annotations

import csv
from http import HTTPStatus
from pathlib import Path
from typing import Any

from ..analysis.run_times import read_rows
from ..control.arm_reach import arm_reach_from
from ..live_config import LiveConfigError, load_live_config
from ..logs_api import LOG_NAME, LogNotFound
from ..status import now_s
from .arm import arm_from_layout
from .layout import LayoutError, layout_name, load_layout
from .live_scene import live_scene
from .replay import timeline_from_log

REPLAY_LAYOUT = "v1"  # the logs that can be played again were recorded in the V1 cell, whatever layout is in use now
V2_LOG = "; V2 cell"  # how the first line of a V2 run's log goes on (control/v2_service.py LOG_WORDS)
LOG_PROBLEMS = (OSError, UnicodeDecodeError, csv.Error)


def _config(context: Any) -> Any:
    """The settings the backend runs with; a context without them gets live_config.json as it is on disk."""
    config = getattr(context, "config", None)
    if config is None and getattr(context, "config_store", None) is not None:
        config = context.config_store.config_source()
    return config if config is not None else load_live_config()


def _run_status(context: Any) -> dict[str, Any] | None:
    """The run's status; while a run is active, with every row of its log (the status itself keeps only the newest)."""
    service = getattr(context, "run", None)
    if service is None:
        return None
    status = dict(service.status())
    log = status.get("run_log")
    if log and status.get("state") not in (None, "IDLE") and Path(log).is_file():
        try:
            status["events"] = read_rows(Path(log))[1]
        except LOG_PROBLEMS:
            pass
    return status


def cell_now(context: Any) -> dict[str, Any]:
    config = _config(context)
    layout = load_layout(layout_name(config), config)
    vision = getattr(context, "vision", None)
    scene = live_scene(layout, _run_status(context), context.poller.snapshot(), vision.summary() if vision is not None else None,
                       now_s())
    return {"layout": layout, "scene": scene}


def cell_replay(context: Any, name: str) -> dict[str, Any]:
    if not LOG_NAME.match(name or ""):
        raise LogNotFound(f"{name!r} is not a run log name (YYYYmmdd_HHMMSS.csv)")
    path = Path(context.logs_dir) / name
    if not path.is_file():
        raise LogNotFound(f"no run log {name} in {context.logs_dir}")
    try:
        banner, rows = read_rows(path)
    except LOG_PROBLEMS as error:
        raise LogNotFound(f"run log {name} cannot be read: {error}") from error
    if V2_LOG in (banner or ""):  # its rows are conveyor outputs of two robots: the V1 reader would take them for the object belt
        raise LogNotFound(f"run log {name} was recorded on the V2 cell: the Cell view cannot play a V2 run again yet")
    config = _config(context)
    layout = load_layout(REPLAY_LAYOUT, config)
    return timeline_from_log(layout, path.stem, banner, rows, arm_reach_from(config) or arm_from_layout(layout))


def handle_cell_get(context: Any, parts: list[str]) -> tuple[int, Any] | None:
    """(HTTP code, body) for the two routes, None for any other path."""
    try:
        if parts == ["api", "cell"]:
            return HTTPStatus.OK, cell_now(context)
        if len(parts) == 4 and parts[:3] == ["api", "cell", "replay"] and getattr(context, "logs_dir", None) is not None:
            return HTTPStatus.OK, cell_replay(context, parts[3])
    except LogNotFound as error:
        return HTTPStatus.NOT_FOUND, {"error": str(error)}
    except (LayoutError, LiveConfigError) as error:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"the cell layout cannot be loaded: {error}"}
    return None
