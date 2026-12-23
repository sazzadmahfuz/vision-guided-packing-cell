"""JSON endpoints of cell_live. Standard library only. Each returns (HTTP code, body) or None.

GET  /api/components             every component status, the CONFIRM list and the server time
GET  /api/components/<id>        one component with its history and raw reply (UI drawer)
POST /api/components/<id>/check  run that check now
GET  /api/run                    the real run
POST /api/run/gate               the gate checklist item by item, never a token
POST /api/run/arm | start | pause | resume | skip | abort | estop | belt-stop | clear-alarm
GET  /api/run/hand, POST /api/run/hand-start | hand-press   Home and the jog of one arm of the V2 cell (control/hand_presses.py)
GET  /api/vision                 counts, detections, the "ready" flag (or NOT_OBSERVABLE)
POST /api/vision/start           start the camera and the model
POST /api/depth/snapshot         save one depth snapshot in testing/depth_snapshots (this PC only)
GET  /api/logs, /api/logs/<file> the HARDWARE RUN logs in testing/live_runs
GET  /api/cell                   the cell layout in use and the live scene (cellview/README.md)
GET  /api/cell/replay/<file>     one HARDWARE RUN log as a timeline that the Cell view plays again
GET  /api/config, POST /api/config   the lab fields of live_config.json, validated saves
GET  /api/ports                  camera indexes and serial ports on this PC
GET  /api/calibration, POST /api/calibration/<action>   the Calibration tab (calibration_routes.py)
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from . import calibration_routes
from .analysis.run_progress import box_progress
from .cellview.api import handle_cell_get
from .control.depth_snapshot import save_snapshot
from .control.depth_stream import depth_state, depth_view
from .control import hand_presses
from .control.idle_stop import belt_switch, long_run, long_stop, output_test
from .control.vision_v2 import v2_reply
from .live_config import LiveConfigError
from .status import now_s
from .v2_cell import is_v2

RUN_ACTIONS = ("arm", "start", "gate", "pause", "resume", "skip", "abort", "estop", "belt-stop", "clear-alarm")
BODY_ACTIONS = ("arm", "start", "gate")
V2_BELT_ACTIONS = ("belt-a-stop", "belt-a-run", "belt-b-stop", "belt-b-run")  # the V2 cell's two small conveyors, no run active
V2_OUTPUT_TEST = "output-test"
V2_LONG_STOP = "long-stop"
V2_LONG_RUN = "long-run"
V2_HAND, V2_HAND_START, V2_HAND_PRESS = "hand", "hand-start", "hand-press"
NOT_AVAILABLE = "this backend was started without it"


def _parts(path: str) -> list[str]:
    return [part for part in path.strip("/").split("/") if part]


def handle_get(context: Any, path: str) -> tuple[int, Any] | None:
    parts = _parts(path)
    poller = context.poller
    if parts == ["api", "components"]:
        asked = getattr(context, "restart_needed", None)
        return HTTPStatus.OK, {"components": poller.snapshot(), "unconfirmed_config": context.unknowns(), "server_time": now_s(),
                               "restart_needed": asked() if callable(asked) else ""}
    if len(parts) == 3 and parts[:2] == ["api", "components"]:
        if parts[2] not in poller.checks:
            return HTTPStatus.NOT_FOUND, {"error": f"unknown component {parts[2]}"}
        return HTTPStatus.OK, poller.detail(parts[2])
    if parts == ["api", "run", V2_HAND] and context.run is not None:  # the arms by hand: where each stands, the jog that is active
        return HTTPStatus.OK, hand_presses.view(context.run)
    if parts == ["api", "run"] and context.run is not None:
        status = context.run.status()
        return HTTPStatus.OK, {**status, "progress": box_progress(status)}
    if parts == ["api", "vision"]:
        vision = getattr(context, "vision", None)
        if vision is None:
            return HTTPStatus.OK, {"state": "NOT_OBSERVABLE", "reason": NOT_AVAILABLE, "counts": {}, "detections": [],
                                   "depth_quality": None, "frame_max_age_s": None}
        summary = vision.summary()
        if is_v2(getattr(vision, "config", None)):  # no V1 positions, reach or belt rules on the V2 cell (control/vision_v2.py)
            return HTTPStatus.OK, {**v2_reply(vision, summary), "depth": depth_state(vision), "frame_max_age_s": _frame_max_age_s(vision)}
        return HTTPStatus.OK, {**summary, "depth": depth_state(vision), **depth_view(vision, summary),
                               "frame_max_age_s": _frame_max_age_s(vision)}
    if parts[:2] == ["api", "logs"] and getattr(context, "logs_dir", None) is not None:
        return _logs(context, parts)
    if parts[:2] == ["api", "cell"]:
        return handle_cell_get(context, parts)
    if parts == ["api", "config"] and getattr(context, "config_store", None) is not None:
        return HTTPStatus.OK, context.config_store.describe()
    if parts == ["api", "ports"] and getattr(context, "ports", None) is not None:
        return HTTPStatus.OK, context.ports()
    if parts[:2] == ["api", "calibration"]:
        return calibration_routes.handle_get(context, parts)
    return None


def _frame_max_age_s(vision: Any) -> float | None:
    """The gate's limit on the age of the camera picture (control.camera_frame_max_age_s), for the Live screen."""
    config = getattr(vision, "config", None)
    if config is None or not hasattr(config, "value"):
        return None
    try:
        value = config.value("control", "camera_frame_max_age_s")
    except LiveConfigError:
        return None
    return None if value is None else float(value)


def _logs(context: Any, parts: list[str]) -> tuple[int, Any]:
    from .logs_api import LogNotFound, list_logs, read_log

    if len(parts) == 2:
        return HTTPStatus.OK, {"folder": str(context.logs_dir), "logs": list_logs(context.logs_dir)}
    try:
        return HTTPStatus.OK, read_log(context.logs_dir, parts[2])
    except LogNotFound as error:
        return HTTPStatus.NOT_FOUND, {"error": str(error)}


def handle_post(context: Any, path: str, body: dict[str, Any]) -> tuple[int, Any] | None:
    parts = _parts(path)
    poller = context.poller
    if len(parts) == 4 and parts[:2] == ["api", "components"] and parts[3] == "check":
        if parts[2] not in poller.checks:
            return HTTPStatus.NOT_FOUND, {"error": f"unknown component {parts[2]}"}
        poller.check_now(parts[2])
        return HTTPStatus.OK, poller.detail(parts[2])
    if len(parts) == 3 and parts[:2] == ["api", "run"] and parts[2] in V2_BELT_ACTIONS and context.run is not None:
        belt, action = parts[2].rsplit("-", 1)  # "belt-a-stop": the small conveyor belt_a, stop (control/idle_stop.py)
        return HTTPStatus.OK, belt_switch(context.run, belt.replace("-", "_"), action)
    if parts == ["api", "run", V2_LONG_STOP] and context.run is not None:  # the long conveyor to its stop level, no run active
        return HTTPStatus.OK, long_stop(context.run)
    if parts == ["api", "run", V2_LONG_RUN] and context.run is not None:  # the long conveyor toward the M1 Pro, no run active, stops by itself
        return HTTPStatus.OK, long_run(context.run)
    if parts == ["api", "run", V2_HAND_START] and context.run is not None:  # Home or Jog: gate, arm token and Start in one call
        reply = calibration_routes.run_action(context, "arm", lambda: hand_presses.begin(context.run, body))
        return HTTPStatus.OK, reply if "ok" in reply else {"ok": False, "message": "; ".join(reply.get("problems", [])), **reply}
    if parts == ["api", "run", V2_HAND_PRESS] and context.run is not None:  # one step of the jog that is active
        return HTTPStatus.OK, hand_presses.press(context.run, body)
    if parts == ["api", "run", V2_OUTPUT_TEST] and context.run is not None:  # one conveyor output of the V2 cell, no run active
        return HTTPStatus.OK, output_test(context.run, body.get("output"), body.get("value"))
    if len(parts) == 3 and parts[:2] == ["api", "run"] and parts[2] in RUN_ACTIONS and context.run is not None:
        method = getattr(context.run, parts[2].replace("-", "_"))
        act = (lambda: method(body)) if parts[2] in BODY_ACTIONS else method
        return HTTPStatus.OK, calibration_routes.run_action(context, parts[2], act)  # no Arm or Start while that tab holds a robot
    if parts == ["api", "vision", "start"] and getattr(context, "vision", None) is not None:
        return HTTPStatus.OK, context.vision.start_async()
    if parts == ["api", "depth", "snapshot"] and getattr(context, "snapshots_dir", None) is not None:
        return save_snapshot(context)
    if parts == ["api", "config"] and getattr(context, "config_store", None) is not None:
        return _save_config(context, body)
    if parts[:2] == ["api", "calibration"]:
        return calibration_routes.handle_post(context, parts, body)
    return None


def _save_config(context: Any, body: dict[str, Any]) -> tuple[int, Any]:
    if context.run is not None and context.run.active:
        return HTTPStatus.CONFLICT, {"saved": False, "problems": ["a run is active: settings cannot change now"]}
    result = context.config_store.save(body)
    if not result["saved"]:
        return HTTPStatus.BAD_REQUEST, result
    if getattr(context, "reload", None) is not None:
        result["reloaded"] = context.reload()
    return HTTPStatus.OK, result
