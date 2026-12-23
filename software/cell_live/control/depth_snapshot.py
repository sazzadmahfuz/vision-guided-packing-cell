"""Depth snapshots: one camera picture with its depth, saved from the console (POST /api/depth/snapshot).

testing/depth_snapshots/<YYYYmmdd_HHMMSS>/ (not in git) holds three files:
  color.jpg         the camera picture the latest detections came from, with nothing drawn on it
  depth_u16le.bin   the depth taken with that very picture
  meta.json         the numbers; it is written last, so a folder without it is not complete
analysis/depth_report.py works out the heights again from these files, without the camera.

Only the POST route calls save_snapshot(): no thread, no timer, no motion, no outputs, and nothing is saved while a
run is active. DISPLAY ONLY: no robot move, no gate item and no pick height uses these numbers.
Standard library only; the JPEG is made with the OpenCV that Choton's vision code already loaded.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from ..adapters.realsense_source import DEPTH_WINDOW_PX
from ..live_config import REPO_ROOT
from . import depth_stream
from .runlog import file_sha256

DEPTH_SNAPSHOTS_DIR = REPO_ROOT / "testing" / "depth_snapshots"
MAX_SNAPSHOTS = 100  # SETTING: about 200 MB, as the depth of one is 1280 x 720 x 2 bytes = 1.8 MB, plus its picture
COLOR_FILE, DEPTH_FILE, META_FILE = "color.jpg", "depth_u16le.bin", "meta.json"
KIND = "MEASURED: one camera picture with its depth, display only (no robot move uses it)"
DEPTH_FORMAT = "uint16 little-endian row-major, 0 = no value"
LIMIT_NAMES = ("min_valid_pct", "max_rms_mm")  # the limits in the saved rule, in the order of depth_stream.LIMIT_KEYS
SNAPSHOT_NAME = re.compile(r"\d{8}_\d{6}")  # how a folder name starts: one that a person renamed still counts

_save_lock = threading.Lock()  # one save at a time, so two requests cannot pass the limit together


class _NotMade(RuntimeError):
    """The JPEG or meta.json could not be made, and nothing was written. The text is the error in the reply."""


def save_snapshot(context: Any, clock: Callable[[], float] = time.time) -> tuple[int, dict[str, Any]]:
    """Save the picture of the latest detections with its depth. Returns (HTTP code, reply).
    clock: wall-clock time in s, for the folder name and saved_at."""
    if context.run is not None and context.run.active:
        return _error(409, "a run is active: save depth snapshots between runs")
    vision = getattr(context, "vision", None)
    state = depth_stream.depth_state(vision)
    if not state["available"]:
        return _error(409, state["reason"])
    session = vision.session
    latest = getattr(session, "latest", None)  # read once: everything that is saved belongs to this one frame
    if latest is None:
        return _error(409, "no picture with detections yet")
    frame, objects = latest[0], [dict(found) for found in latest[1]]
    saved_at, age_s = time.localtime(clock()), round(session.clock() - latest[2], 3)  # [2]: the session's clock
    source = session.source()
    raw = source.depth_raw(frame) if hasattr(source, "depth_raw") else None
    if raw is None:
        return _error(409, "depth for this picture is no longer kept: press again")
    folder = Path(context.snapshots_dir)
    try:
        with _save_lock:
            count = _count(folder)
            if count >= MAX_SNAPSHOTS:
                return _error(409, f"{count} snapshots in {folder.as_posix()}: move them away first")
            jpeg = _jpeg(vision, frame)
            # the age counts from the end of the detection, as detections_age_s on the console (not from the camera)
            head = {"kind": KIND, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", saved_at), "detections_age_s": age_s}
            # this session, not vision.session again: that is a new one when the camera was started again
            meta = _meta_json(head, SimpleNamespace(session=session, config=vision.config), source, raw, frame, objects)
            folder = _new_folder(folder, time.strftime("%Y%m%d_%H%M%S", saved_at))
            _write(folder, jpeg, raw["data"], meta)
    except _NotMade as error:
        return _error(500, str(error))
    except OSError as error:
        return _error(500, f"could not write {folder.as_posix()}: {error}")
    return 200, {"ok": True, "message": f"depth snapshot saved: {folder.as_posix()}", "folder": folder.as_posix(),
                 "files": [COLOR_FILE, DEPTH_FILE, META_FILE], "count": count + 1, "limit": MAX_SNAPSHOTS}


def code_rule() -> dict[str, Any]:
    """The rule of this code, as meta.json keeps it (the report names each difference)."""
    return {"plane_grid": list(depth_stream.PLANE_GRID), "object_grid": depth_stream.OBJECT_GRID,
            "height_percentile": depth_stream.HEIGHT_PERCENTILE, "min_height_samples": depth_stream.MIN_HEIGHT_SAMPLES,
            "depth_window_px": DEPTH_WINDOW_PX}


def corners_mm(area_mm: Any) -> list[tuple[float, float]]:
    """The corners of the pick area in robot mm, in the order of depth_stream._belt_pixels()."""
    x_min, x_max, y_min, y_max = (float(value) for value in area_mm)
    return [(x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max)]


def _error(code: int, text: str) -> tuple[int, dict[str, Any]]:
    return code, {"ok": False, "error": text}


def _count(parent: Path) -> int:
    """The snapshot folders in parent, also the ones that are not complete (they take up space too)."""
    entries = parent.iterdir() if parent.is_dir() else ()
    return sum(1 for entry in entries if SNAPSHOT_NAME.match(entry.name) and entry.is_dir())


def _jpeg(vision: Any, frame: Any) -> bytes:
    """The camera picture as it is: the overlay is drawn on a copy (Choton's yolo_lib.py line 303: out = frame.copy())."""
    try:
        ok, encoded = vision.choton.vision_lib.cv2.imencode(".jpg", frame)
        if not ok:
            raise ValueError("the picture could not be encoded")
        return encoded.tobytes()
    except Exception as error:  # OpenCV has its own error class, and every failure must give a clear reply
        raise _NotMade(f"could not make the JPEG of the camera picture: {error}") from error


def _floats(values: Any) -> list[float] | None:
    return None if values is None else [float(value) for value in values]


def _meta_json(head: dict[str, Any], view: Any, source: Any, raw: dict[str, Any], frame: Any,
               objects: list[dict[str, Any]]) -> bytes:
    """meta.json as strict JSON. view: the session and the config of this frame. The boxes, the corners of the pick
    area and the intrinsics are not rounded, so the report samples the same pixels."""
    try:
        depth_quality, heights = depth_stream.measure_frame(view, source, frame, objects)
        area_mm, camera = getattr(view.session, "pick_area_mm", None), view.config.raw.get("camera", {})
        # the same conditions as measure_frame(), which gives its reason when the corners cannot be found
        located = area_mm and hasattr(view.session, "robot_pixel") and getattr(view.session, "H", True) is not None
        limits = {name: (camera.get(key) or {}).get("value") for name, key in zip(LIMIT_NAMES, depth_stream.LIMIT_KEYS)}
        meta = {
            **head,
            "color": {"width_px": int(frame.shape[1]), "height_px": int(frame.shape[0])},
            "depth": {"width_px": raw["width_px"], "height_px": raw["height_px"], "format": DEPTH_FORMAT,
                      "unit_m": raw["depth_unit_m"], "aligned_to": "color (rs.align)"},
            "intrinsics": source.color_intrinsics() if hasattr(source, "color_intrinsics") else None,
            "view_range_mm": list(depth_stream.view_range_mm(view.config)),
            "pick_area_mm": _floats(area_mm),
            "pick_area_corners_px": [_floats(view.session.robot_pixel(*corner)) for corner in corners_mm(area_mm)]
            if located else None,
            "detections": [{"type": found.get("type"), "box": _floats(found.get("box")), "edge": bool(found.get("edge")),
                            "off_belt": bool(found.get("off_belt")), "height_mm": height, "height_note": note}
                           for found, (height, note) in zip(objects, heights)],
            "depth_quality": depth_quality,
            "rule": {**code_rule(), **limits},
            "config_sha256": file_sha256(view.config.path),
            "calibration_sha256": file_sha256(view.config.path_value("calibration", "file")),
        }
        return (json.dumps(meta, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except Exception as error:  # a camera or calibration error must give a clear reply, and nothing is saved
        raise _NotMade(f"could not measure the depth of this picture: {error}") from error


def _new_folder(parent: Path, stamp: str) -> Path:
    """A new folder for one snapshot. mkdir() makes it or fails, so two snapshots never share one."""
    parent.mkdir(parents=True, exist_ok=True)
    for number in range(1, MAX_SNAPSHOTS + 2):
        folder = parent / (stamp if number == 1 else f"{stamp}_{number}")
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            continue  # this name is taken, for example by a snapshot of the same second
    raise FileExistsError(f"every name from {stamp} to {stamp}_{MAX_SNAPSHOTS + 1} is taken")


def _write(folder: Path, jpeg: bytes, depth: bytes, meta: bytes) -> None:
    (folder / COLOR_FILE).write_bytes(jpeg)
    (folder / DEPTH_FILE).write_bytes(depth)
    unfinished = folder / f"{META_FILE}.part"
    unfinished.write_bytes(meta)
    unfinished.replace(folder / META_FILE)  # last and in one step: a folder with meta.json is complete
