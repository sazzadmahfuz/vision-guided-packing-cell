"""The camera's picture of the moment a V2 run pauses, with its depth, kept so the case can be looked at afterwards.

Run 20261210_184446 paused with 'box not seen' on the pink box and no picture of that moment existed: the cause (the
console detected with the model of 14 Nov, adapters/choton.py) was found two days later, from another picture.

testing/pause_pictures/<YYYYmmdd_HHMMSS>/ (not in git) holds color.jpg, depth_u16le.bin and meta.json in the form of a
depth snapshot (control/depth_snapshot.py), so  python -m tools.box_cases FOLDER  shows what each arm finds on it.

grab() takes the picture the step looked at out of memory before the arms move (a new one only when the step had none
or an old one); save() writes it after they are parked. Nothing is sent anywhere, no number of it is used by a move,
and neither of the two ever raises: a run must not end because of its pictures. Standard library only.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from ..live_config import REPO_ROOT
from . import depth_snapshot
from .states import OPERATOR_PAUSE
from .v2_states import BY_HAND

PAUSE_PICTURES_DIR = REPO_ROOT / "testing" / "pause_pictures"
STEP_PICTURES_DIR = REPO_ROOT / "testing" / "step_pictures"
MAX_PICTURES = 60  # SETTING: about 120 MB (the depth of one picture is 1.8 MB, plus its colour picture)
MAX_STEP_PICTURES = 200  # SETTING: two a box, so 100 boxes and about 400 MB; then the run log asks to move them away
FRESH_S = 5.0  # SETTING: the step's own picture is kept when it is younger than this; else a new one is taken
NOT_FOR = (BY_HAND, OPERATOR_PAUSE)  # nothing went wrong in these pauses
KIND = "MEASURED: the camera picture of a paused run with its depth, display only (no robot move uses it)"


def grab(ctx: Any) -> dict[str, Any] | None:
    """The picture this pause is about, its labels and its depth; None when the camera gives none."""
    try:
        vision = ctx.vision
        if not hasattr(vision, "source"):
            return None
        seen = getattr(ctx, "seen", None)
        if seen is not None and ctx.clock() - seen[2] <= FRESH_S:
            frame, objects, taken = seen[0], seen[1], "the one the step looked at"
        else:
            frame = vision.read()
            objects, taken = vision.detect(frame), "taken when the run paused"
        source = vision.source()
        raw = source.depth_raw(frame)
        if raw is None:
            return None
        return {"frame": frame, "objects": [dict(found) for found in objects], "raw": raw, "taken": taken,
                "intrinsics": source.color_intrinsics(), "cv2": vision.choton.vision_lib.cv2}
    except Exception:  # no camera, a stand-in without depth: no picture, and the pause goes on
        return None


def keep_step(ctx: Any, step: str, parent: Path | None = None) -> None:
    """The picture an arm step works from, kept with its depth in every run (testing/step_pictures, not in git). Asked
    for on 14 Dec 2026: card and lid sat beside the middle of the blue and the pink box and no picture of a box at the
    M1 Pro's stop from a run that finished existed, so nothing could be measured afterwards."""
    save(grab(ctx), ctx.log, step, "the picture this step worked from", parent=parent or STEP_PICTURES_DIR, what="step", most=MAX_STEP_PICTURES)


def save(grabbed: dict[str, Any] | None, log: Any, step: str, words: str, clock: Callable[[], float] = time.time,
         parent: Path | None = None, what: str = "pause", most: int | None = None) -> Path | None:
    """Write the folder and name it in the run log. Returns the folder, or None when nothing was kept."""
    if grabbed is None:
        return None
    parent = Path(parent or PAUSE_PICTURES_DIR)
    try:
        count = depth_snapshot._count(parent)
        if count >= (most or MAX_PICTURES):
            log.event(f"no picture of this {what} was kept: {count} are in {parent.as_posix()}, move them away")
            return None
        frame, raw = grabbed["frame"], grabbed["raw"]
        ok, encoded = grabbed["cv2"].imencode(".jpg", frame)
        if not ok:
            raise ValueError("the picture could not be encoded")
        saved_at = time.localtime(clock())
        meta = {
            "kind": KIND, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", saved_at),
            "run": Path(str(getattr(log, "path", ""))).stem, "step": step, "pause": words, "picture": grabbed["taken"],
            "color": {"width_px": int(frame.shape[1]), "height_px": int(frame.shape[0])},
            "depth": {"width_px": raw["width_px"], "height_px": raw["height_px"], "format": depth_snapshot.DEPTH_FORMAT,
                      "unit_m": raw["depth_unit_m"], "aligned_to": "color (rs.align)"},
            "intrinsics": grabbed["intrinsics"],
            "detections": [{"type": found.get("type"), "conf": found.get("conf"), "box": [float(value) for value in found["box"]],
                            "edge": bool(found.get("edge")), "from_depth": bool(found.get("from_depth"))}
                           for found in grabbed["objects"] if found.get("box") is not None],
        }
        folder = depth_snapshot._new_folder(parent, time.strftime("%Y%m%d_%H%M%S", saved_at))
        depth_snapshot._write(folder, encoded.tobytes(), raw["data"], (json.dumps(meta, indent=2, default=str) + "\n").encode("utf-8"))
        log.event(f"the camera's picture of this {what} is kept with its depth in {folder.as_posix()} ({grabbed['taken']})")
        return folder
    except Exception as error:  # a full disk, a picture that does not encode: said, and the pause goes on
        log.event(f"the picture of this {what} was not kept: {type(error).__name__}: {error}")
        return None
