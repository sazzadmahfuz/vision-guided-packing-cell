"""The Run screen's side of an arm moved by the operator's presses (v2_hand.py). Standard library only.

Three things. begin: Home or Jog pressed with no run active. It is the run's own gate, its one-time arm token and
its Start in one call, with the operator's switch "my hand is on the physical emergency stop"; the token never
leaves the program. press: one step of the jog that is active, handed to the run and answered when the arm has
done it or the step was refused. view: where each arm stands as it was last read, and the hand run that is active.
Nothing here sends anything to a robot: the gate, the token and the run are control/v2_service.py's, the moves
control/v2_hand.py's.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any

from .calibration_robot import KINDS
from .v2_hand import IDLE_END_S, MAX_STEP_DEG, MAX_STEP_MM, STATES, HandRun, where
from .v2_hand_gate import asked
from .v2_mark_run import drive_speed

STEPS_MM, STEPS_DEG = (1, 5, 10, 25), (5, 15)  # SETTING: what the pad offers; a press may ask for at most MAX_STEP_MM and MAX_STEP_DEG
START_WAIT_S = 2.0  # a press right after Jog waits this long for the run to take its step
ANSWER_WAIT_S = 90.0  # how long a press waits for the arm (the M1 Pro's move may take control.move_reply_timeout_s)
NO_V2_RUN = "this console does not run the V2 cell (cell.layout): Home and the jog are part of the V2 cell's run service"
STARTING = "a start is already under way: wait for its answer"
_BEGIN = threading.Lock()  # Home and Jog are one press each: a second press must not open the robot a second time
PRESS_WORDS = "a press names an axis (x, y, z or r) and a step, or home, or done"


def _v2(service: Any) -> bool:
    return callable(getattr(service, "nova_link", None))


def running(service: Any) -> HandRun | None:
    """The hand run that is active now (not a box cycle, an arm test or the calibration drive), or None."""
    hand = getattr(service, "hand", None)
    steps = getattr(getattr(service, "controller", None), "steps", ()) if hand is not None and service.active else ()
    return hand if steps and steps[0] in STATES.values() else None


def parse(body: dict[str, Any]) -> tuple | str:
    """("x", 10.0), ("home",) or ("done",) from the page's body; else the words why it is none of them."""
    if body.get("do") in ("home", "done"):
        return (body["do"],)
    axis, step = body.get("axis"), body.get("step")
    if axis not in ("x", "y", "z", "r") or isinstance(step, bool) or not isinstance(step, (int, float)) or not math.isfinite(step) or step == 0:
        return PRESS_WORDS
    limit, unit = (MAX_STEP_DEG, "deg") if axis == "r" else (MAX_STEP_MM, "mm")
    if abs(step) > limit:
        return f"one press moves at most {limit:g} {unit}"
    return (axis, float(step))


def begin(service: Any, body: dict[str, Any]) -> dict[str, Any]:
    """Home or Jog of one arm, with no run active: gate, arm token and Start."""
    ask = asked(body)
    if not _v2(service):
        return {"ok": False, "message": NO_V2_RUN, "problems": [NO_V2_RUN]}
    if ask is None:
        return {"ok": False, "message": "name the robot (m1 or nova) and what it shall do (home or jog)", "problems": []}
    name, doing = KINDS[ask["robot"]].name, "Home" if ask["what"] == "home" else "the jog"
    if getattr(service, "starting", False) or not _BEGIN.acquire(blocking=False):
        return {"ok": False, "message": f"{name}: {doing} is not started: {STARTING}", "problems": [STARTING]}
    try:
        armed = service.arm({"hand_on_estop": body.get("hand_on_estop") is True, "boxes": 1, "hand": ask})
        if not armed.get("armed"):
            problems = list(armed.get("problems", []))
            return {"ok": False, "message": f"{name}: {doing} is not started: " + "; ".join(problems), "problems": problems}
        reply = service.start({"token": armed["token"], "boxes": 1})
    finally:
        _BEGIN.release()
    if not reply.get("started"):
        problems = list(reply.get("problems", []))
        return {"ok": False, "message": f"{name}: {doing} did not start: " + "; ".join(problems), "problems": problems}
    words = (f"the {name} goes to its park place: keep clear of it" if ask["what"] == "home" else
             f"the {name} is switched on for the jog: one step per press, look before each one. End jog switches it off")
    return {"ok": True, "message": words, "run_log": reply.get("run_log"), "notes": list(reply.get("notes", []))}


def press(service: Any, body: dict[str, Any]) -> dict[str, Any]:
    """One press of the pad: handed to the jog that is active, answered when the arm has done it or refused it."""
    hand = running(service) if _v2(service) else None
    if hand is None or hand.what != "jog":
        return {"ok": False, "message": "no jog is active: switch one on with Jog first"}
    name = KINDS[hand.key].name
    if body.get("robot") not in (None, hand.key):
        return {"ok": False, "message": f"the jog that is active is the {name}'s"}
    state, soon_s = service.status().get("state"), time.monotonic() + START_WAIT_S
    while state == "IDLE" and service.active and time.monotonic() < soon_s:  # Start has just answered: the run enters its step in a moment
        time.sleep(0.02)
        state = service.status().get("state")
    if state != STATES[(hand.key, "jog")].value:
        then = "press Resume to go on, or Abort" if state == "PAUSED" else "press Abort to end it"
        return {"ok": False, "message": f"the jog of the {name} is {state}: {then}"}
    ask = parse(body)
    if isinstance(ask, str):
        return {"ok": False, "message": ask}
    if not hand.ask(ask):
        return {"ok": False, "message": f"the {name} has not done the press before: one step per press"}
    deadline_s = time.monotonic() + ANSWER_WAIT_S
    while not hand.wait(0.1):
        if not service.active or getattr(service.controller, "_estopped", False):
            return {"ok": False, "message": f"the jog of the {name} was stopped before the press was done", "pose": where(hand)}
        if time.monotonic() > deadline_s:
            return {"ok": False, "message": f"the {name} gave no answer within {ANSWER_WAIT_S:g} s: look at the arm and at the run's state"}
    return dict(hand.said)


def _last_read(service: Any, key: str) -> list[float] | None:
    """Where the arm stood when its feedback check last read it (nothing is asked of the robot here)."""
    if key == "m1":
        pose = (getattr(getattr(service.link, "last_packet", None), "fields", None) or {}).get("pose_xyzr")
    else:
        last = getattr(getattr(service.poller, "checks", {}).get("nova_feedback"), "last", None)
        pose = (last[1] if last and isinstance(last[1], dict) else {}).get("pose_mm_deg")
    return [round(float(value), 1) for value in pose[:6]] if pose and len(pose) >= 4 and None not in pose[:4] else None


def view(service: Any) -> dict[str, Any]:
    """What the Run screen shows of the arms by hand. Nothing is sent and no check is run."""
    if not _v2(service):
        return {"possible": False, "why_not": NO_V2_RUN, "robots": {}, "active": None}
    hand = running(service)
    active = None
    if hand is not None:
        left_s = max(0.0, IDLE_END_S - (service.clock() - hand.last_s)) if hand.what == "jog" and hand.begun else None
        active = {"robot": hand.key, "what": hand.what, "state": service.status().get("state"), "turn_deg": hand.turn_deg,
                  "floor_z_mm": round(hand.floor_z_mm, 1), "ceiling_z_mm": round(hand.ceiling_z_mm, 1), "said": dict(hand.said),
                  "ends_in_s": None if left_s is None else round(left_s)}
    robots = {key: {"name": kind.name, "pose": where(hand) if hand is not None and hand.key == key else _last_read(service, key),
                    "speed_percent": drive_speed(service.config, key)} for key, kind in KINDS.items()}
    return {"possible": True, "why_not": "", "robots": robots, "active": active, "steps_mm": list(STEPS_MM), "steps_deg": list(STEPS_DEG),
            "max_step_mm": MAX_STEP_MM, "max_step_deg": MAX_STEP_DEG}
