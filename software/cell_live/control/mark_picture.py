"""The camera's picture of a place where the calibration drive got no reading, kept so the cause can be seen afterwards.

The first drive on the cell (run 20261214_133557, M1 Pro) read the mark at 0 of 10 places, and no picture of any of
them existed: the log could not say whether the code was hidden by the arm, not readable, or not on the tool.

testing/mark_pictures/<run>_place_<NN>.jpg (not in git; beside testing/live_runs, where the run's log is) is the very
picture the reader looked at, unchanged. keep() never raises, nothing is sent anywhere and no number of it is used by
a move: a drive must not end because of its pictures. Standard library only (the picture is encoded by the OpenCV the
camera's own code already loaded).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..live_config import REPO_ROOT

FOLDER = "mark_pictures"
MAX_PICTURES = 300  # SETTING: about 75 MB (one picture of 1280 x 720 px is about 0.25 MB)
LOOK = ("no place gave a reading: the kept pictures show what the camera saw. The code must sit on the tool, flat, "
        "face up, with its white edge, and be seen past the arm from above")


def cv2_of(vision: Any) -> Any:
    """The OpenCV module the camera's own code loaded; None where there is none (no camera, a stand-in)."""
    return getattr(getattr(getattr(vision, "choton", None), "vision_lib", None), "cv2", None)


def folder_for(log_path: Any) -> Path | None:
    """Where this run's pictures go: testing/mark_pictures for a log in testing/live_runs, else a folder beside the
    log. None for a log without a place of its own."""
    path = Path(str(log_path or ""))
    if not path.is_absolute():
        return None
    return (path.parent.parent if path.parent.name == "live_runs" else path.parent) / FOLDER


def _shown(path: Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()  # short, as the project folder names it
    except ValueError:
        return path.as_posix()


def keep(frame: Any, cv2: Any, log_path: Any, place_number: int) -> str:
    """The words for the log and the screen: where the picture is kept, or why it is not. '' when there is no
    picture to keep (the reading failed before the camera gave one), nothing that can write one, or no place for it."""
    parent = folder_for(log_path)
    if frame is None or parent is None or not hasattr(cv2, "imencode"):
        return ""
    try:
        parent.mkdir(parents=True, exist_ok=True)
        count = sum(1 for _ in parent.glob("*.jpg"))
        if count >= MAX_PICTURES:
            return f"no picture of this place was kept: {count} are in {_shown(parent)}, move them away"
        ok, encoded = cv2.imencode(".jpg", frame)
        if not ok:
            raise ValueError("the picture could not be encoded")
        path = parent / f"{Path(str(log_path)).stem}_place_{int(place_number):02d}.jpg"
        path.write_bytes(encoded.tobytes())
        return f"the camera's picture of this place is kept: {_shown(path)}"
    except Exception as error:  # a full disk, a picture that does not encode: said, and the drive goes on
        return f"the picture of this place was not kept ({type(error).__name__}: {error})"
