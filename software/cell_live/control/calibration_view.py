"""What the Calibration tab shows: the session as plain values, the page's seven steps with whether each is open and
done, and one sentence that says what to do next. Standard library only. The page computes nothing itself.

A step is open only when the one before is done. Three are not strictly in line, on purpose: the drive (the arm
carries its printed mark by itself, calibration_drive.py) needs only a chosen robot, the result can be saved after
the robot was let go (the work stays), and the park place and travel height need only a connected robot, so they can
be taught again without a new calibration.
"""

from __future__ import annotations

from typing import Any

from ..adapters.rigid_fit import MIN_PAIRS
from ..adapters.tool_mark import MARK_IDS, MARK_SIDE_MM
from ..status import FAIL, UNKNOWN
from . import calibration_drive as drive, calibration_files as files
from .calibration_crosses import MAX_CROSSES
from .calibration_robot import KINDS, RobotProblem, state_words
from .depth_stream import depth_state

ADVISED = "6 to 8 tape crosses where this robot works, 2 of them on top of a box (two heights make the fit better)"


def _rounded(values: Any, digits: int) -> list[float] | None:
    return None if values is None else [round(float(value), digits) for value in values]


def robot_now(held: Any) -> dict[str, Any]:
    """The held robot's state as a lamp and words, and where it stands, from one fresh packet."""
    try:
        reading = held.read()
    except RobotProblem as error:
        return {"state": FAIL, "words": str(error), "position": None}
    lamp, words = state_words(held.kind, reading["mode"])
    pose = reading["pose"]
    return {"state": lamp, "words": words, "position": {
        "x_mm": round(pose[0], 1), "y_mm": round(pose[1], 1), "z_mm": round(pose[2], 1),
        "angles_deg": _rounded(pose[3:6] if held.kind.key == "nova" else pose[3:4], 1),
        "joints_deg": _rounded([value for value in reading["joints"] if value is not None], 2)}}


def steps(session: Any) -> list[dict[str, Any]]:
    work, chosen, connected = session.work, session.robot_key is not None, session.holding
    enough = work.picture is not None and len(work.crosses) >= MIN_PAIRS
    return [
        {"id": "robot", "open": True, "done": chosen},
        {"id": "drive", "open": chosen, "done": bool((session.drive.get("report") or {}).get("ended")) and work.complete()},
        {"id": "connect", "open": chosen, "done": connected},
        {"id": "crosses", "open": connected, "done": enough},
        {"id": "touch", "open": connected and enough, "done": work.complete()},
        {"id": "result", "open": work.complete(), "done": bool(work.saved and work.saved["ok"])},
        {"id": "teach", "open": connected, "done": bool(session.taught and session.taught["ok"])},
    ]


def next_words(session: Any) -> str:
    """One sentence: what the person does next."""
    work, name = session.work, KINDS[session.robot_key].name if session.robot_key else ""
    if not name:
        return "Choose the robot to calibrate."
    marks = sum(1 for cross in work.crosses if cross.get("mark"))
    if drive.is_running(session):
        return drive.now_words(session, name)
    if drive.armed(session):
        return f"The drive of the {name} is armed: keep clear of the arm, a hand on the emergency stop, and press Start the drive."
    if work.saved and work.saved["ok"]:
        return "Done: the calibration is in use. Teach the park place and the travel height if they changed, then press Let go."
    if work.complete():
        return "Every cross has its position: look at the result and press Save and use."
    if marks >= MIN_PAIRS and marks == len(work.crosses) and work.fit is None and work.known_mark is None:
        return (f"The mark was read at {marks} places. Once only: connect the {name}, freeze a picture, click ONE tape cross and touch "
                "it with the tool's tip (touch ONE tape cross: it gives the mark's height above the tip, which is saved for every later drive).")
    if not session.holding:
        return f"Connect the {name}." + (" The crosses and positions recorded so far are kept." if work.crosses else "")
    if work.picture is None:
        return "Guide the arm out of the camera's view, then press Freeze picture. Or, with the printed mark on the tool: Read the mark on the tool."
    if len(work.crosses) < MIN_PAIRS:
        return f"Click the tape crosses in the picture, in order: {ADVISED}. {len(work.crosses)} clicked so far."
    number = work.next_number()
    if number is not None:
        return f"Guide the tool tip exactly onto cross {number} and press Record position. More crosses can still be clicked."
    return work.fit_problem or "Record the position at every cross."


def mark_words(fit: dict[str, Any]) -> str:
    """Where the fit found the tool's mark, as one sentence; '' for a fit from touched crosses only."""
    offset = fit.get("offset_mm")
    if offset is None:
        return ""
    sure = "" if fit.get("offset_sd_mm") is None else f", known to {fit['offset_sd_mm']:.1f} mm"
    return (f"The mark sits {offset[0]:.1f}, {offset[1]:.1f}, {offset[2]:.1f} mm from the tool's tip and turns with the "
            f"{fit['mark_on']} (from {fit['offset_from']}{sure}).")


def state(session: Any) -> dict[str, Any]:
    """Everything GET /api/calibration answers. Python numbers only, so the reply needs no JSON default."""
    work, key, held, config = session.work, session.robot_key, session.held, session.config
    in_use = files.in_use(config)
    errors = work.errors_mm()
    picture, fit, left_s = work.picture, work.fit, session.lets_go_in_s()
    camera = depth_state(getattr(session.context, "vision", None))
    return {
        "robots": [{"key": one.key, "name": one.name, "hand_guiding": "switched by this software" if one.software_drag else "the drag button on its arm",
                    "in_use": in_use.get(one.key), "approval_problem": session.approval_problem(one.key)} for one in KINDS.values()],
        "robot": key, "robot_name": KINDS[key].name if key else None,
        "run_active": session.run_active(),
        "connected": held is not None,
        "hand_guiding": None if held is None or not held.kind.software_drag else held.dragging,
        "robot_now": robot_now(held) if held is not None else {"state": UNKNOWN, "words": "not connected", "position": None},
        "lets_go_in_s": None if left_s is None else round(left_s), "idle_limit_s": round(session.idle_limit_s),
        "camera": {"ready": bool(camera["available"]), "reason": camera["reason"]},
        "picture": None if picture is None else {"number": work.picture_number, "width_px": picture.width_px, "height_px": picture.height_px, "taken": picture.taken},
        "crosses": [{"number": number, "u": cross["u"], "v": cross["v"], "depth_mm": round(cross["depth_mm"], 1), "robot_mm": _rounded(cross["robot_mm"], 2),
                     "mark": bool(cross.get("mark")),
                     "error_mm": None if error is None else round(error, 2)} for number, (cross, error) in enumerate(zip(work.crosses, errors), 1)],
        "crosses_wanted": {"least": MIN_PAIRS, "most": MAX_CROSSES, "advised": ADVISED},
        "current": work.next_number(),
        "fit": None if fit is None else {"mean_error_mm": round(fit["mean_error_mm"], 2), "max_error_mm": round(fit["max_error_mm"], 2), "crosses": len(fit["errors_mm"]),
                                         "mark_words": mark_words(fit)},
        "mark": None if key is None else {"id": MARK_IDS[key], "side_mm": MARK_SIDE_MM},
        "drive": drive.view(session),
        "fit_problem": work.fit_problem,
        "limits": dict(zip(("goal_mm", "redo_mm", "crosses_min"), files.limits(config))),
        "result": session.result(),
        "saved": work.saved,
        "taught": session.taught,
        "taught_now": files.taught_now(config, key) if key else {},
        "steps": steps(session),
        "next": next_words(session),
        "message": session.message,
    }
