"""One reading of the mark on the tool, for the Calibration tab. Standard library only (the detector is an adapter).

The robot must stand still: its position is read, then a camera picture is taken that is NEWER than that reading, then
the position is read again, and the two must agree. The camera's own frame of that picture is searched for this
robot's printed code (adapters/tool_mark.py); the depth of that very picture over the code gives the camera's point.
The pair is complete at once: nothing is clicked and nothing is touched. Nothing here sends a command to a robot: the
arm is moved by a person's hand (read), or stands where the calibration drive brought it (take, from v2_mark_run.py).
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

from ..adapters import mark_fit, tool_mark
from ..adapters.realsense_source import DEPTH_WINDOW_PX
from . import calibration_files as files
from .calibration_crosses import Refused
from .calibration_picture import NoPicture, freeze_with_frame
from .calibration_robot import STILL_MM
from .mark_picture import cv2_of

DEPTH_SHARE = 0.6  # SETTING: the depth is the median over a window this share of the code's side (inside its black edge)
FRAME_WAIT_S = 3.0  # SETTING: how long a reading waits for a camera picture that is newer than the robot's still reading
FRAME_POLL_S = 0.05


def newer_picture(vision: Any, max_age_s: float | None, since_s: float, clock: Callable[[], float] = time.monotonic,
                  sleep: Callable[[float], None] = time.sleep) -> tuple[Any, Any]:
    """(the frozen picture, its frame), taken after `since_s` on `clock`. A picture from before could show the arm
    while it still moved. NoPicture says why there is none; Refused when the camera brings no newer one in time."""
    while True:
        waited_s = clock() - since_s
        age_s = (getattr(vision, "session", None).status() if getattr(vision, "session", None) is not None else {}).get("frame_age_s")
        if age_s is None or age_s < waited_s:
            return freeze_with_frame(vision, max_age_s)  # says itself why there is no picture at all
        if waited_s > FRAME_WAIT_S:
            raise Refused(f"the camera brought no new picture within {FRAME_WAIT_S:g} s (its newest is {age_s:.1f} s old): "
                          "look at the Vision screen, then read again")
        sleep(FRAME_POLL_S)


def take(work: Any, key: str, name: str, still_pose: Callable[[], dict[str, Any]], read_now: Callable[[], dict[str, Any]],
         vision: Any, config: Any, find: Any = None) -> str:
    """One reading added to `work` (the Calibration tab's CrossWork). still_pose / read_now: the robot's own position
    as {"pose", "joints"}, the first from a robot that stands still. The sentence for the page; Refused, NoPicture or
    the reader's own error says why not."""
    before = still_pose()
    since_s = time.monotonic()
    age_s = config.value("control", "camera_frame_max_age_s") if config is not None else None
    picture, frame = newer_picture(vision, None if age_s is None else float(age_s), since_s)
    try:
        return _pair(work, key, name, before, read_now, picture, frame, vision, config, find)
    except Exception as error:
        error.frame = frame  # the drive keeps the picture of a place without a reading (control/mark_picture.py)
        raise


def _pair(work: Any, key: str, name: str, before: dict[str, Any], read_now: Callable[[], dict[str, Any]], picture: Any, frame: Any,
          vision: Any, config: Any, find: Any) -> str:
    """The second half of take(): the mark found in this picture, checked, and added to `work` as one pair."""
    try:
        found = (find or tool_mark.find)(frame, tool_mark.MARK_IDS[key], cv2_of(vision))
    except tool_mark.NoMark as error:
        raise Refused(str(error)) from error
    after = read_now()
    if math.dist(before["pose"][:3], after["pose"][:3]) > STILL_MM:
        raise Refused(f"the {name} moved while the camera took its picture: it must stand still for a reading")
    # The mark is flat paper: the median depth over most of it is steadier than a few pixels at its middle, and for a
    # flat thing seen at a slant the median of a window about the middle is still the middle's depth.
    depth_mm = picture.depth_mm_at(found["u"], found["v"], max(DEPTH_WINDOW_PX, int(found["side_px"] * DEPTH_SHARE) | 1))
    if depth_mm is None:
        raise Refused("the camera measured no distance at the mark (a glare, or the mark is not flat): turn the tool a little and read again")
    problem = tool_mark.size_problem(found["side_px"], depth_mm, picture.intrinsics["fx_px"])
    if problem:
        raise Refused(problem)
    work.known_mark = files.saved_mark(config, key)
    return work.add_mark(picture, found, depth_mm, after["pose"][:3], mark_fit.turns(key, after["pose"], after["joints"]), name)


def read(session: Any) -> str:
    """The press "Read the mark on the tool": one reading of the robot this tab holds, moved by hand."""
    held = session.held
    if held is None:
        raise Refused("connect the robot first: the mark is read while this tab holds the robot")
    return take(session.work, held.kind.key, held.name, held.still_pose, held.read, getattr(session.context, "vision", None),
                session.config, getattr(session, "find_mark", None))


__all__ = ["NoPicture", "Refused", "newer_picture", "read", "take"]
