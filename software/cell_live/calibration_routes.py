"""The Calibration tab's endpoints. Standard library only. Each handler returns (HTTP code, body) or None.

GET  /api/calibration               the session as the page shows it (control/calibration_view.py)
GET  /api/calibration/picture.jpg   the frozen camera picture (server.py sends the bytes)
POST /api/calibration/robot         choose the robot: {"robot": "m1" | "nova"}
POST /api/calibration/connect       clear an alarm, enable the robot, M1 Pro: hand-guiding on ({"estop_in_reach": true})
POST /api/calibration/drag          M1 Pro hand-guiding on or off: {"on": true | false}
POST /api/calibration/release       Let go: hand-guiding off, robot disabled
POST /api/calibration/stay          nothing but "a person is here": the robot is held for another 10 minutes
POST /api/calibration/freeze        take one camera picture with its depth; the crosses start again
POST /api/calibration/cross         one tape cross at a picture pixel: {"u": px, "v": px}
POST /api/calibration/undo          take the last cross out, or the one named: {"number": n}
POST /api/calibration/reset         take every cross out
POST /api/calibration/record        the robot's position now, for the next cross or the one named: {"number": n}
POST /api/calibration/save          write the calibration file and name it in the settings
POST /api/calibration/park          where the robot stands now becomes its park place
POST /api/calibration/travel        the height the robot stands at now becomes its travel height
POST /api/calibration/arm           the calibration drive: its gate item by item, and armed when every item holds ({"hand_on_estop": true})
POST /api/calibration/drive         start the armed drive: the arm carries its printed mark from place to place (control/v2_mark_run.py)
POST /api/calibration/resume        a paused drive goes on
POST /api/calibration/halt          the drive is ended: the arm finishes its move and goes to its park place (the run's Abort)
Every POST answers {"ok", "message", "state"} and counts as a request for the 10 minute watchdog; a GET does not,
so a page left open does not keep a robot enabled. POSTs are accepted from this PC only (server.CONTROL_PREFIXES).
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any, Callable

from .control import calibration_drive as drive
from .control.calibration_view import state

BASE = "/api/calibration"
PICTURE_PATH = f"{BASE}/picture.jpg"
ACTIONS = ("robot", "connect", "drag", "release", "stay", "freeze", "cross", "mark", "undo", "reset", "record", "save", "park", "travel",
           "arm", "drive", "resume", "halt")
PATHS = (BASE, PICTURE_PATH, *(f"{BASE}/{action}" for action in ACTIONS))  # every path the page may use (tests/test_web_static.py)
GUARDED_RUN_ACTIONS = ("gate", "arm", "start")
NOT_AVAILABLE = "this backend was started without the Calibration tab's session"


def handle_get(context: Any, parts: list[str]) -> tuple[int, Any] | None:
    session = getattr(context, "calibration", None)
    if parts != ["api", "calibration"]:
        return None
    if session is None:
        return HTTPStatus.NOT_FOUND, {"error": NOT_AVAILABLE}
    return HTTPStatus.OK, state(session)


def handle_post(context: Any, parts: list[str], body: dict[str, Any]) -> tuple[int, Any] | None:
    if len(parts) != 3 or parts[:2] != ["api", "calibration"] or parts[2] not in ACTIONS:
        return None
    session = getattr(context, "calibration", None)
    if session is None:
        return HTTPStatus.NOT_FOUND, {"error": NOT_AVAILABLE}
    session.touch()  # a person is at the page
    actions: dict[str, Callable[[], dict[str, Any]]] = {
        "robot": lambda: session.choose(body.get("robot")),
        "connect": lambda: session.hold(body.get("estop_in_reach")),
        "drag": lambda: session.drag(body.get("on")),
        "release": session.let_go,
        "stay": session.stay,
        "freeze": session.freeze,
        "cross": lambda: session.add_cross(body.get("u"), body.get("v")),
        "mark": session.read_mark,
        "undo": lambda: session.remove(body.get("number")),
        "reset": session.reset,
        "record": lambda: session.record(body.get("number")),
        "save": session.save,
        "park": lambda: session.teach("park"),
        "travel": lambda: session.teach("travel"),
        "arm": lambda: drive.arm(session, body.get("hand_on_estop"), body.get("clear")),
        "drive": lambda: drive.start(session),
        "resume": lambda: drive.resume(session),
        "halt": lambda: drive.halt(session),
    }
    reply = actions[parts[2]]()
    return HTTPStatus.OK, {**reply, "state": state(session)}


def picture_jpeg(context: Any) -> bytes | None:
    """The frozen picture's JPEG, or None while there is none."""
    picture = getattr(getattr(getattr(context, "calibration", None), "work", None), "picture", None)
    return None if picture is None else picture.jpeg


def run_action(context: Any, action: str, do: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """A run action (POST /api/run/<action>) with the Calibration tab in mind. No run starts while the tab holds a
    robot: Arm and Start are refused and the gate shows why. The SOFTWARE STOP lets the robot go first, so the
    conveyors can be switched off through its dashboard port, and is then done as always. Every other action, and
    every action of a backend without the session, is done unchanged: nothing here can stand in the way of a stop."""
    session = getattr(context, "calibration", None)
    if session is None or action not in (*GUARDED_RUN_ACTIONS, "estop"):
        return do()
    if action == "estop":
        try:
            words = session.let_go("the SOFTWARE STOP was pressed")["message"] if session.holding else ""
        except Exception as error:  # the stop itself is still done
            words = f"the Calibration tab could not let go of its robot: {error}"
        reply = do()
        return {**reply, "message": f"{reply.get('message', '')} Calibration tab: {words}".strip()} if words else reply
    held = session.holding_words()
    if not held:
        return do()
    if action == "arm":
        return {"armed": False, "problems": [held], "notes": []}
    if action == "start":
        return {"started": False, "problems": [held]}
    reply = do()  # the gate, item by item: its own items stay, and the first one says who holds the robot
    item = {"number": 0, "title": "No robot held by the Calibration tab", "ok": False, "problems": [held]}
    return {**reply, "ok": False, "items": [item, *reply.get("items", [])], "problems": [held, *reply.get("problems", [])]}
