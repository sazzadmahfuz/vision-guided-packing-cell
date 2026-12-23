"""The console's second live picture: the depth picture of a RealSense D435 (camera.kind = realsense).

With an ordinary USB camera there is no depth picture, and depth_state() says so in one line, so
the console never shows an empty frame without a reason. The picture is encoded with the OpenCV
that Choton's vision code already loaded (no new import here).

depth_view() adds the depth quality of the object belt and the height of each card and candy above
the belt to GET /api/vision (standard library only; the source hands out Python floats).
DISPLAY ONLY: no robot move, no gate item and no pick height uses these numbers.
"""

from __future__ import annotations

import threading
import weakref
from typing import Any

from ..adapters.realsense_source import source_factory
from ..depth_plane import (QUALITY_KEYS, camera_height_mm, deproject, fit_plane, height_mm, one_decimal, percentile,
                           quality, quality_unknown, rms_mm)

__all__ = ["QUALITY_KEYS", "depth_jpeg", "depth_state", "depth_view", "measure_frame", "view_range_mm"]

DEFAULT_RANGE_MM = (250.0, 900.0)
NO_DEPTH_CAMERA = ("this camera gives no depth picture (camera.kind is usb). A RealSense D435 with camera.kind = realsense "
                   "gives one")
# SETTING: belt samples across x and y of the pick area (96): well over the 10 points a plane needs, few enough
# for a reply every second.
PLANE_GRID = (12, 8)
OBJECT_GRID = 5  # SETTING: 5 x 5 samples in the middle half of an object's pixel box, clear of the belt at its outline
MIN_HEIGHT_SAMPLES = 5  # SETTING: fewer valid samples on an object give no height (a few stray values are no top)
# SETTING: same rule as the D435 pick program, notebooks/week-05/Choton/Choton_Week5_Notebook.md line 108 at commit
# d6b58e8 on main: the 20th percentile of the depths over the middle half of the box, about the 80th percentile of the
# heights above the fitted belt plane; CONFIRM against that program's code when it is pushed.
HEIGHT_PERCENTILE = 80.0
BELT_KINDS = ("card", "candy")
LIMIT_KEYS = ("depth_quality_min_valid_pct", "depth_quality_max_rms_mm")
NOT_ON_BELT = "measured only on the object belt (CONFIRM)"
# A card seen outside control.pick_area_mm can lie on a filled box at the box slot (vision_session.box_present)
OUTSIDE = "outside the pick area, where the belt plane is not measured"
AT_EDGE = "at a picture edge"
NO_CALIBRATION = "no camera calibration: the pick area cannot be found in the picture"
CHANGED = "the picture changed while the reply was built"

_cache_lock = threading.Lock()  # several HTTP threads ask GET /api/vision at once
_cache: dict[str, Any] = {}  # the last result: frame and source (weak), objects, quality, heights


def view_range_mm(config: Any) -> tuple[float, float]:
    """(near, far) of the grey scale of the depth picture: white at near, black at far."""
    camera = getattr(config, "raw", {}).get("camera", {})
    near, far = ((camera.get(key) or {}).get("value") for key in ("depth_view_near_mm", "depth_view_far_mm"))
    return (float(near), float(far)) if near is not None and far is not None and far > near else DEFAULT_RANGE_MM


def _depth_source(vision: Any) -> Any:
    session = getattr(vision, "session", None)
    source = session.source() if session is not None and hasattr(session, "source") else None
    return source if hasattr(source, "depth_picture") else None


def depth_state(vision: Any) -> dict[str, Any]:
    """For GET /api/vision: is there a depth picture, and if not, why."""
    config = getattr(vision, "config", None)
    near_mm, far_mm = view_range_mm(config)
    state = {"available": False, "reason": "", "near_mm": near_mm, "far_mm": far_mm}
    if config is None or source_factory(config) is None:
        state["reason"] = NO_DEPTH_CAMERA
    elif _depth_source(vision) is None:
        state["reason"] = "the RealSense is not started: open Vision and press Start camera"
    else:
        state["available"] = True
    return state


def depth_view(vision: Any, summary: dict[str, Any]) -> dict[str, Any]:
    """For GET /api/vision: {depth_quality, detections}. Each detection row gains height_mm and height_note.

    depth_quality is None or a dict with QUALITY_KEYS. height_mm is None or mm above the object-belt plane,
    1 decimal, display only: no robot move uses it. Only Python numbers, so the reply needs no JSON default.
    """
    rows = [{**row, "height_mm": None, "height_note": ""} for row in summary.get("detections") or []]
    source = _depth_source(vision)
    if source is None:
        return {"depth_quality": None, "detections": rows}
    try:
        depth_quality, heights = _measure(vision, source, rows)
    except Exception as error:  # GET /api/vision must never break on the depth
        depth_quality, heights = _unknown(f"depth view failed: {error}", rows)
    for row, (height, note) in zip(rows, heights):
        row["height_mm"], row["height_note"] = height, note
    return {"depth_quality": depth_quality, "detections": rows}


Result = tuple[dict[str, Any], list[tuple[float | None, str]]]


def _no_height(row: dict[str, Any], note: str, found: dict[str, Any] | None = None) -> tuple[None, str]:
    """found is the raw object of the row when it is known: only it carries off_belt (control/detections.py)."""
    if row.get("type") not in BELT_KINDS:
        return None, NOT_ON_BELT
    if row.get("edge"):
        return None, AT_EDGE
    return None, OUTSIDE if found is not None and found.get("off_belt") else note


def _unknown(reason: str, rows: list[dict[str, Any]]) -> Result:
    return quality_unknown(reason), [_no_height(row, "no depth check (see the depth quality)") for row in rows]


def _same_objects(rows: list[dict[str, Any]], objects: list[dict[str, Any]]) -> bool:
    return len(rows) == len(objects) and all(
        row.get(key) == found.get(key) for row, found in zip(rows, objects) for key in ("type", "x_robot", "y_robot"))


def _limits(config: Any) -> tuple[float, float] | str:
    """(min valid %, max RMS mm) from live_config.json, or why they are missing (no value is made up here)."""
    camera = getattr(config, "raw", {}).get("camera", {})
    found_limits: list[float] = []  # min valid %, then max RMS mm (the order of LIMIT_KEYS)
    for key in LIMIT_KEYS:
        value = (camera.get(key) or {}).get("value")
        if value is None:
            return f"camera.{key} is not set in live_config.json"
        found_limits.append(float(value))
    return found_limits[0], found_limits[1]


def _missing(vision: Any, source: Any, session: Any, frame: Any) -> str:
    """Why the depth check cannot run on this frame, or ""."""
    if not hasattr(source, "depth_samples") or not hasattr(source, "depth_for") or source.depth_for(frame) is None:
        return "no depth picture was kept with the picture the detections came from"
    if not hasattr(source, "color_intrinsics"):
        return "the camera gives no colour intrinsics"
    if not hasattr(session, "robot_pixel") or not getattr(session, "pick_area_mm", None):
        return "no pick area in the picture (control.pick_area_mm and the camera calibration)"
    if getattr(session, "H", True) is None:  # VisionSession without Choton's homography: robot_pixel would fail
        return NO_CALIBRATION
    limits = _limits(getattr(vision, "config", None))
    return limits if isinstance(limits, str) else ""


def measure_frame(vision: Any, source: Any, frame: Any, objects: list[dict[str, Any]]) -> Result:
    """depth_view()'s rules on one given frame; its raw detections are also the rows. No cache; source errors are raised."""
    reason = _missing(vision, source, vision.session, frame)
    return _unknown(reason, objects) if reason else _compute(source, vision.session, frame, objects, objects,
                                                             _limits(vision.config))


def _measure(vision: Any, source: Any, rows: list[dict[str, Any]]) -> Result:
    session = vision.session
    latest = getattr(session, "latest", None)
    if not latest:
        return _unknown("no detections yet: the depth is measured on the picture they came from", rows)
    frame, objects = latest[0], latest[1]
    if not _same_objects(rows, objects):
        return _unknown(CHANGED, rows)
    with _cache_lock:
        cached = _cached(frame, source, objects)
        if cached is not None:
            return cached
        reason = _missing(vision, source, session, frame)
        if reason:
            return _unknown(reason, rows)
        result = _compute(source, session, frame, objects, rows, _limits(vision.config))
        _store(frame, source, objects, result)
        return result


def _cached(frame: Any, source: Any, objects: Any) -> Result | None:
    if not _cache or _cache["key"] != id(frame) or _cache["frame"]() is not frame or _cache["source"]() is not source:
        return None
    if _cache["objects"] is not objects:  # the same picture detected again: its objects can differ
        return None
    return dict(_cache["quality"]), list(_cache["heights"])


def _store(frame: Any, source: Any, objects: Any, result: Result) -> None:
    try:
        references = weakref.ref(frame), weakref.ref(source)
    except TypeError:  # a frame without weak references is not kept: the next reply measures again
        _cache.clear()
        return
    _cache.update(key=id(frame), frame=references[0], source=references[1], objects=objects,
                  quality=dict(result[0]), heights=list(result[1]))


def _inside(u_px: float, v_px: float, box: tuple[float, ...]) -> bool:
    return box[0] <= u_px <= box[2] and box[1] <= v_px <= box[3]


def _belt_pixels(session: Any, objects: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """A grid over the pick area (corners from robot mm through the calibration, bilinear between them in the
    picture), without the samples inside any object's pixel box, so the items do not tilt the plane."""
    x_min, x_max, y_min, y_max = (float(value) for value in session.pick_area_mm)
    corners = [session.robot_pixel(x, y) for x, y in ((x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max))]
    boxes = [tuple(float(value) for value in found["box"]) for found in objects if found.get("box") is not None]
    columns, lines = PLANE_GRID
    pixels = []
    for i in range(columns):
        s = (i + 0.5) / columns  # cell centres: no sample on the border of the pick area
        for j in range(lines):
            t = (j + 0.5) / lines
            weights = ((1 - s) * (1 - t), s * (1 - t), s * t, (1 - s) * t)
            u_px = sum(w * float(corner[0]) for w, corner in zip(weights, corners))
            v_px = sum(w * float(corner[1]) for w, corner in zip(weights, corners))
            if not any(_inside(u_px, v_px, box) for box in boxes):
                pixels.append((u_px, v_px))
    return pixels


def _object_pixels(box: Any) -> list[tuple[float, float]]:
    """OBJECT_GRID x OBJECT_GRID pixels over the middle half of the pixel box (x1, y1, x2, y2)."""
    x1, y1, x2, y2 = (float(value) for value in box)
    steps = [0.25 + 0.5 * k / (OBJECT_GRID - 1) for k in range(OBJECT_GRID)]
    return [(x1 + (x2 - x1) * a, y1 + (y2 - y1) * b) for b in steps for a in steps]


def _compute(source: Any, session: Any, frame: Any, objects: list[dict[str, Any]], rows: list[dict[str, Any]],
             limits: tuple[float, float]) -> Result:
    """limits: (min valid %, max RMS mm) from _limits()."""
    intrinsics = source.color_intrinsics()
    pixels = _belt_pixels(session, objects)
    depths_mm = source.depth_samples(frame, pixels)
    points = [deproject(u, v, d, intrinsics) for (u, v), d in zip(pixels, depths_mm) if d is not None]
    # valid_pct counts only the samples that were not skipped for lying inside an object's pixel box
    valid_pct = 100.0 * len(points) / len(pixels) if pixels else None
    plane = fit_plane(points)
    plane_rms_mm = rms_mm(points, plane) if plane is not None else None
    camera_mm = camera_height_mm(plane) if plane is not None else None
    depth_quality = quality(valid_pct, plane_rms_mm, camera_mm, limits[0], limits[1])
    heights = []
    for row, found in zip(rows, objects):
        if depth_quality["state"] != "OK" or plane is None:
            heights.append(_no_height(row, f"no height while the depth quality is {depth_quality['state']}", found))
        elif row.get("type") not in BELT_KINDS or row.get("edge") or found.get("off_belt"):
            heights.append(_no_height(row, "", found))
        elif found.get("box") is None:
            heights.append((None, "no pixel box"))
        else:
            heights.append(_object_height(source, frame, found["box"], intrinsics, plane))
    return depth_quality, heights


def _object_height(source: Any, frame: Any, box: Any, intrinsics: dict[str, Any], plane: Any) -> tuple[float | None, str]:
    pixels = _object_pixels(box)
    depths_mm = source.depth_samples(frame, pixels)
    above_mm = [height_mm(deproject(u, v, d, intrinsics), plane) for (u, v), d in zip(pixels, depths_mm) if d is not None]
    if len(above_mm) < MIN_HEIGHT_SAMPLES:
        return None, f"too few depth values on it ({len(above_mm)} of {len(pixels)})"
    top_mm = one_decimal(percentile(above_mm, HEIGHT_PERCENTILE))
    return top_mm, f"top of {len(above_mm)} depth values, display only"


def depth_jpeg(vision: Any) -> bytes | None:
    """The newest depth picture as JPEG, or None when there is none."""
    source = _depth_source(vision)
    if source is None:
        return None
    try:
        picture = source.depth_picture(*view_range_mm(getattr(vision, "config", None)))
        if picture is None:
            return None
        ok, encoded = vision.choton.vision_lib.cv2.imencode(".jpg", picture)
    except Exception:  # a picture that cannot be drawn must never break the stream
        return None
    return encoded.tobytes() if ok else None
