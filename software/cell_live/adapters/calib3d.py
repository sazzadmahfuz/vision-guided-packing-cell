"""Choton's 3D calibrations of the D435, used read-only: where a detected object is for each robot.

The files are his (notebooks/week-06/Choton/code/config/calib3d_m1.json and calib3d_nova.json, made with his
21_realsense_calibrate.py) and so is the maths, repeated here so that the console needs none of his modules:

- top of an object: the 20th percentile of the valid depths in the middle half of its box (yolo_lib.top_depth):
  almost the highest point, but not one noisy pixel;
- camera point: ((u - cx) / fx * z, (v - cy) / fy * z, z) in mm (realsense_lib.deproject);
- robot point: R x camera point + t (realsense_lib.cam_to_robot).

numpy comes with the depth picture (the camera source hands its own in); nothing is imported here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .choton import read_json

MIDDLE_SHARE = 0.5  # of the box, each way
TOP_PERCENTILE = 20
MIN_DEPTH_VALUES = 10
SAME_CAMERA_SHARE = 0.01  # the focal length now and in the calibration file may differ by this share


def load(path: Path | None) -> dict[str, Any] | None:
    """R, t and what the file says about itself, or None when there is no readable calibration."""
    if path is None or not Path(path).is_file():
        return None
    try:
        found = read_json(Path(path))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or "R" not in found or "t" not in found:
        return None
    return found


def top_depth_mm(np: Any, depth: Any, box: Any, unit_mm: float) -> float | None:
    """Distance from the camera to the top of the object in box, in mm; None with too few depth values there."""
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    half_w, half_h = (x2 - x1) * MIDDLE_SHARE / 2, (y2 - y1) * MIDDLE_SHARE / 2
    rows, columns = depth.shape[:2]
    patch = depth[max(0, int(cy - half_h)):min(rows, int(cy + half_h) + 1), max(0, int(cx - half_w)):min(columns, int(cx + half_w) + 1)]
    values = patch[patch > 0]
    if values.size < MIN_DEPTH_VALUES:
        return None
    return float(np.percentile(values, TOP_PERCENTILE)) * unit_mm


def camera_point(intrinsics: dict[str, Any], u: float, v: float, z_mm: float) -> list[float]:
    """Pinhole model of the colour camera; intrinsics as RealSenseSource.color_intrinsics gives them."""
    return [(u - intrinsics["ppx_px"]) / intrinsics["fx_px"] * z_mm, (v - intrinsics["ppy_px"]) / intrinsics["fy_px"] * z_mm, z_mm]


def robot_point(calibration: dict[str, Any], point_mm: list[float]) -> list[float]:
    rotation, shift = calibration["R"], calibration["t"]
    return [round(sum(rotation[row][k] * point_mm[k] for k in range(3)) + shift[row], 1) for row in range(3)]


def other_camera(calibration: dict[str, Any], intrinsics: dict[str, Any]) -> str:
    """'' when the picture now is the one the calibration was made with; otherwise what differs."""
    then = calibration.get("intrinsics") or {}
    if not then:
        return ""
    if (then.get("width"), then.get("height")) != (intrinsics.get("width_px"), intrinsics.get("height_px")):
        return (f"calibrated with a {then.get('width')} x {then.get('height')} picture, the camera now gives "
                f"{intrinsics.get('width_px')} x {intrinsics.get('height_px')}")
    if abs(then.get("fx", 0) - intrinsics["fx_px"]) > SAME_CAMERA_SHARE * intrinsics["fx_px"]:
        return f"calibrated with focal length {then.get('fx'):.0f} px, the camera now has {intrinsics['fx_px']:.0f} px"
    return ""


def positions(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], objects: list[dict[str, Any]],
              calibrations: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Per object: depth_mm of its top and, for each robot with a calibration, that point in the robot's mm.
    An object without depth gets depth_mm None and no robot point."""
    found = []
    for one in objects:
        z_mm = top_depth_mm(np, depth, one["box"], unit_mm) if depth is not None and "box" in one else None
        if z_mm is None:
            found.append({"depth_mm": None, "xyz": {}})
            continue
        point = camera_point(intrinsics, float(one["u"]), float(one["v"]), z_mm)
        found.append({"depth_mm": round(z_mm, 1), "xyz": {robot: robot_point(calibration, point) for robot, calibration in calibrations.items()}})
    return found
