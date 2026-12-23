"""The Calibration tab's side of the calibration drive. Standard library only.

Four presses. Check and arm: the run's own gate for this robot's drive, item by item, and a one-time arm token when
every item holds. Start: within the token's time. Go on: a paused drive. Stop the drive: the run's Abort, after which
the arm goes to its park place. Nothing here sends anything to a robot: the gate, the token and the run are
control/v2_service.py's, the moves control/v2_mark_run.py's. A robot this tab holds for hand-guiding is let go
first, because the run opens the robot itself. The token stays in the program: the page only says "armed".
"""

from __future__ import annotations

from typing import Any

from .v2_mark_run import STEPS

DRIVING = "the calibration drive is running: its readings come in by themselves. Wait for its end, or press Stop the drive"
NO_V2_RUN = "this console does not run the V2 cell (cell.layout): the calibration drive is part of the V2 cell's run service"


def _run(session: Any) -> Any:
    run = getattr(session.context, "run", None)
    return run if callable(getattr(run, "nova_link", None)) else None  # the V2 run service


def is_running(session: Any) -> bool:
    """A run is active and it is this drive (not a box cycle or an arm test started on the Run screen)."""
    run = _run(session)
    steps = getattr(getattr(run, "controller", None), "steps", ()) if run is not None and run.active else ()
    return bool(steps) and steps[0] in STEPS.values()


def arm(session: Any, hand_on_estop: Any, clear: Any = False) -> dict[str, Any]:
    with session._lock:
        key, run = session.robot_key, _run(session)
        if key is None:
            return session._say(False, "choose the robot first")
        if run is None:
            return session._say(False, NO_V2_RUN)
        if run.active:
            return session._say(False, "a run is active: the drive is armed when it has ended")
        if session.held is not None:  # the run opens the robot itself
            let = session.let_go("the calibration drive opens the robot itself")
            if not let["ok"]:
                return let
        body = {"hand_on_estop": hand_on_estop is True, "clear": clear is True, "boxes": 1, "calibrate": key}
        gate = run.gate(body)
        session.drive = {"gate": {"ok": bool(gate.get("ok")), "items": gate.get("items", []), "notes": gate.get("notes", [])}, "report": None}
        if not gate.get("ok"):
            return session._say(False, f"the drive is not armed: {len(gate.get('problems', []))} thing(s) to put right, listed in step 2")
        reply = run.arm(body)
        if not reply.get("armed"):
            return session._say(False, "the drive is not armed: " + "; ".join(reply.get("problems", [])))
        session.drive.update(token=reply["token"], armed_until_s=session.clock() + float(reply["expires_in_s"]), armed_for_s=float(reply["expires_in_s"]))
        return session._say(True, f"armed for {reply['expires_in_s']:g} s: keep clear of the arm, then press Start the drive")


def armed(session: Any) -> bool:
    drive = session.drive
    return bool(drive.get("token")) and session.clock() < drive.get("armed_until_s", 0.0)


def start(session: Any) -> dict[str, Any]:
    with session._lock:
        run, token = _run(session), session.drive.pop("token", None)
        if run is None:
            return session._say(False, NO_V2_RUN)
        if token is None:
            return session._say(False, "the drive is not armed: press Check and arm first")
        if session.held is not None:
            return session._say(False, "this tab holds the robot again: press Check and arm once more (it lets go first)")
        run.calibration = session  # only for this call: a Start from anywhere else finds no tab and is refused (v2_mark_run.launch)
        try:
            reply = run.start({"token": token, "boxes": 1})
        finally:
            run.calibration = None
        if not reply.get("started"):
            return session._say(False, "the drive did not start: " + "; ".join(reply.get("problems", [])))
        return session._say(True, "the drive has started: keep clear of the arm. Its readings come into the table one by one")


def _with_run(session: Any, action: str, done: str) -> dict[str, Any]:
    run = _run(session)
    if run is not None and action == "abort" and run.starting and getattr(run, "calibration", None) is session:
        return session._say(True, run.abort()["message"])  # this tab's drive is starting: the run ends before its first step
    if run is None or not is_running(session):
        return session._say(False, "no calibration drive is running")
    reply = getattr(run, action)()
    return session._say(bool(reply.get("ok")), f"{done}: {reply.get('message', '')}")


def resume(session: Any) -> dict[str, Any]:
    return _with_run(session, "resume", "the drive goes on")


def after_fault(session: Any) -> str:
    """'' while the drive is not in FAULT; 'stop' after the SOFTWARE STOP (nothing moves any more); else 'alarm': the
    run's Abort then clears the alarm, enables the arm again and sends it to its park place (v2_settle.py)."""
    run = _run(session)
    if run is None or not is_running(session) or run.status().get("state") != "FAULT":
        return ""
    return "stop" if getattr(run.controller, "_estopped", False) else "alarm"


def halt(session: Any) -> dict[str, Any]:
    """The run's Abort."""
    words = {"": "the drive is ended and the arm goes to its park place", "stop": "the drive is ended; after the SOFTWARE STOP no move is sent",
             "alarm": "the drive is ended: the alarm is cleared, the arm is enabled again and goes to its park place. Keep clear"}
    return _with_run(session, "abort", words[after_fault(session)])


def now_words(session: Any, name: str) -> str:
    """What a running drive asks of the person, by its state."""
    status, report = _run(session).status(), session.drive.get("report") or {}
    read = f"{report.get('taken', 0)} of {report.get('places', 0)} places read so far."
    if status.get("state") == "FAULT":
        then = ("nothing moves any more" if after_fault(session) == "stop" else
                "that press clears the alarm, switches the arm on again and sends it to its park place: keep clear")
        return f"The drive of the {name} stopped with a fault: {status.get('fault')}. Look at the arm, then press End the drive ({then}). {read}"
    if status.get("state") == "PAUSED":
        return f"The drive of the {name} is paused: {status.get('pause_reason')}. Put it right and press Go on, or press Stop the drive. {read}"
    return f"The {name} carries its mark by itself: keep clear of the arm, a hand on the emergency stop. {read}"


def view(session: Any) -> dict[str, Any]:
    """The drive as the page shows it. Nothing is sent and no check is run."""
    run, drive = _run(session), session.drive
    running = is_running(session)
    status = run.status() if running else {}
    return {"possible": run is not None, "why_not": "" if run is not None else NO_V2_RUN,
            "gate": drive.get("gate"), "armed": armed(session) and not running, "armed_for_s": drive.get("armed_for_s"),
            "running": running, "after_fault": after_fault(session), "state": status.get("state"), "pause_reason": status.get("pause_reason") or "", "fault": status.get("fault") or "",
            "report": drive.get("report")}
