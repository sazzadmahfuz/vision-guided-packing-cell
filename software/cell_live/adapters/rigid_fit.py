"""The rigid fit of a 3D calibration: the rotation and the shift that take the camera's points to a robot's points.

Kabsch's method, as in the teammate's script (notebooks/week-06/Choton/code/realsense_lib.py, fit_rigid): a rotation
and a shift, no scale, no mirror image. The convention is the one adapters/calib3d.robot_point reads:
robot point = R x camera point + t, both in mm, R as three rows. numpy is imported only when a fit is asked for.
"""

from __future__ import annotations

import math
from typing import Any, Callable

MIN_PAIRS = 4  # the script fits from the fourth cross on; three points fix a rotation but leave no error to judge it by
# SETTING: crosses that spread less than this to the side of their common line (RMS, mm) count as one line. The fit
# could then turn freely about that line and still report a small error. Tape crosses on the cell lie 50 mm and more apart.
LINE_SPREAD_MM = 10.0


class FitError(ValueError):
    """No rigid fit can be made from these points. The text says why, for the page."""


def load_numpy() -> Any:
    import numpy

    return numpy


def fit(camera_points_mm: list[list[float]], robot_points_mm: list[list[float]],
        numpy_loader: Callable[[], Any] = load_numpy) -> dict[str, Any]:
    """{"R": 3 rows, "t": 3 numbers, "errors_mm": one per pair, "mean_error_mm", "max_error_mm"}, all Python floats.
    errors_mm[i] is the distance in mm between R x camera point i + t and robot point i."""
    try:
        np = numpy_loader()
    except ImportError as error:
        raise FitError(f"numpy is needed for the fit (python -m pip install numpy): {error}") from error
    try:
        camera, robot = np.asarray(camera_points_mm, dtype=float), np.asarray(robot_points_mm, dtype=float)
    except (TypeError, ValueError) as error:
        raise FitError(f"a point is not three numbers: {error}") from error
    if camera.ndim != 2 or camera.shape[1] != 3 or camera.shape != robot.shape:
        raise FitError("every cross needs one camera point and one robot point, each with x, y and z")
    if len(camera) < MIN_PAIRS:
        raise FitError(f"the fit needs {MIN_PAIRS} crosses or more, and {len(camera)} have a robot position")
    if not (np.isfinite(camera).all() and np.isfinite(robot).all()):
        raise FitError("a point holds a value that is not a number")
    camera_middle, robot_middle = camera.mean(axis=0), robot.mean(axis=0)
    side_mm = float(np.linalg.svd(camera - camera_middle, compute_uv=False)[1]) / math.sqrt(len(camera))
    if side_mm < LINE_SPREAD_MM:
        raise FitError(f"the crosses lie on one line (they spread only {side_mm:.0f} mm to its side): the fit could turn "
                       "about that line. Put crosses to both sides of it")
    u, _values, vt = np.linalg.svd((camera - camera_middle).T @ (robot - robot_middle))
    sign = 1.0 if float(np.linalg.det(vt.T @ u.T)) >= 0.0 else -1.0  # a rotation, never a mirror image
    rotation = vt.T @ np.diag([1.0, 1.0, sign]) @ u.T
    shift = robot_middle - rotation @ camera_middle
    errors = np.linalg.norm(camera @ rotation.T + shift - robot, axis=1)
    return {"R": [[float(value) for value in row] for row in rotation], "t": [float(value) for value in shift],
            "errors_mm": [float(value) for value in errors], "mean_error_mm": float(errors.mean()),
            "max_error_mm": float(errors.max())}
