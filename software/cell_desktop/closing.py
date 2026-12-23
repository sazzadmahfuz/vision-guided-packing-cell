"""May the window close? Not while a run is active or starting, and not while the Calibration screen holds a
robot: a robot must not be left in the middle of a run, and a person may have the held arm in their hand.

There is no way to force it from here. The run is ended where it is controlled, on the Run screen (Abort sets an
item in the air down and parks both arms); a held robot is let go on the Calibration screen. Then the window
closes. Standard library only.
"""

from __future__ import annotations

from typing import Any

RUN_ACTIVE_TEXT = (
    "A run is active, so CrossPoint stays open.\n\n"
    "End it on the Run screen (Abort) before closing: a robot must not be left in the middle of a run.")
CALIBRATION_HOLDS_TEXT = "The Calibration screen holds the {robot}: press Let go there before closing."
UNKNOWN_TEXT = (
    "CrossPoint cannot tell whether a run is active or a robot is held ({error}), so it stays open.\n\n"
    "Look at the Run screen and the Calibration screen: end a run there (Abort), let go of a held robot, "
    "then close again.")


def run_is_active(app: Any) -> bool:
    """A run is active, or is being started (about 2 s between Start and its first step, while the robots are
    opened and enabled). app: the LiveApp, or None when the console's parts never started."""
    run = getattr(app, "run", None)
    return run is not None and (bool(run.active) or bool(getattr(run, "starting", False)))


def held_robot(app: Any) -> str:
    """The name of the robot the Calibration screen holds (hand-guiding may be on), '' when it holds none."""
    calibration = getattr(app, "calibration", None)
    if calibration is None or not calibration.holding:
        return ""
    return str(getattr(getattr(calibration, "held", None), "name", "") or "robot")


def close_refusal(app: Any) -> str:
    """'' when the window may close, otherwise the words for the operator."""
    try:
        if run_is_active(app):
            return RUN_ACTIVE_TEXT
        robot = held_robot(app)
        return CALIBRATION_HOLDS_TEXT.format(robot=robot) if robot else ""
    except Exception as error:  # not knowing is no reason to drop a robot mid-run or out of a person's hand
        return UNKNOWN_TEXT.format(error=f"{type(error).__name__}: {error}")
