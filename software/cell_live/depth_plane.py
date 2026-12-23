"""The object belt as a plane in the depth picture, and heights above it (standard library only).

A RealSense D435 gives the distance from the camera at each colour pixel. deproject() turns a pixel and its
depth into a point in the camera's frame (mm: x right, y down, z along the optical axis), fit_plane() lays a
plane through the points of the empty object belt, and height_mm() is how far a point lies above that plane.
DISPLAY ONLY: no robot move, no gate item and no pick height uses these numbers; the pick heights stay taught.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

QUALITY_KEYS = ("state", "valid_pct", "plane_rms_mm", "camera_height_mm", "note")
MIN_PLANE_POINTS = 10  # SETTING: fewer points than this give no plane
TRIM_RMS = 3.0  # points farther from the first plane than this many RMS are dropped, then the plane is fitted again
TRIM_FLOOR_MM = 0.01  # SETTING: never trim closer than this (a perfectly flat set has an RMS of 0 mm)
FLAT_SPREAD_RATIO = 1e-6  # SETTING: the second spread of the points below this share of the first = a line, no plane
JACOBI_SWEEPS = 50

Point = tuple[float, float, float]
Plane = tuple[Point, float]  # (unit normal from the camera towards the plane, distance from the camera in mm)


def deproject(u_px: float, v_px: float, depth_mm: float, intrinsics: dict[str, Any]) -> Point:
    """Colour pixel + its depth -> (x, y, z) mm in the camera's frame, pinhole model.

    Lens distortion is left out: a height is the distance to the plane measured at nearly the same pixels as the
    belt around the object, and a smooth distortion shifts both by about the same amount, so it cancels to first
    order; the distortion only enters through the tilt of the plane. color_intrinsics() reports the model and its
    coefficients, so the camera can show whether they are zero (CONFIRM on the camera)."""
    fx_px, fy_px = float(intrinsics["fx_px"]), float(intrinsics["fy_px"])
    if fx_px <= 0.0 or fy_px <= 0.0:
        raise ValueError(f"the colour intrinsics have no focal length (fx {fx_px} px, fy {fy_px} px)")
    z_mm = float(depth_mm)
    return ((float(u_px) - float(intrinsics["ppx_px"])) / fx_px * z_mm,
            (float(v_px) - float(intrinsics["ppy_px"])) / fy_px * z_mm, z_mm)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _eigen(matrix: list[list[float]]) -> tuple[list[float], list[list[float]]]:
    """Eigenvalues and eigenvectors (columns) of a symmetric 3 x 3 matrix by cyclic Jacobi rotations."""
    a = [row[:] for row in matrix]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    scale = sum(abs(a[i][j]) for i in range(3) for j in range(3))
    for _sweep in range(JACOBI_SWEEPS):
        if abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2]) <= 1e-15 * scale:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if a[p][q] == 0.0:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
            t = (1.0 if theta >= 0.0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):  # a = a P
                a[k][p], a[k][q] = c * a[k][p] - s * a[k][q], s * a[k][p] + c * a[k][q]
            for k in range(3):  # a = P^T a
                a[p][k], a[q][k] = c * a[p][k] - s * a[q][k], s * a[p][k] + c * a[q][k]
            for k in range(3):  # v = v P
                v[k][p], v[k][q] = c * v[k][p] - s * v[k][q], s * v[k][p] + c * v[k][q]
    return [a[0][0], a[1][1], a[2][2]], v


def _fit(points: list[Point]) -> Plane | None:
    count = len(points)
    centre = [sum(point[axis] for point in points) / count for axis in range(3)]
    covariance = [[0.0] * 3 for _ in range(3)]
    for point in points:
        d = (point[0] - centre[0], point[1] - centre[1], point[2] - centre[2])
        for i in range(3):
            for j in range(i, 3):
                covariance[i][j] += d[i] * d[j]
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]
    values, vectors = _eigen(covariance)
    order = sorted(range(3), key=lambda index: values[index])
    if not values[order[2]] > 0.0 or values[order[1]] <= FLAT_SPREAD_RATIO * values[order[2]]:
        return None  # all points in one place or on one line: no plane
    normal = [vectors[k][order[0]] for k in range(3)]
    length = math.sqrt(_dot(normal, normal))
    if not length > 0.0:
        return None
    normal = [value / length for value in normal]
    offset_mm = _dot(normal, centre)
    if offset_mm < 0.0:  # the normal points from the camera towards the plane, so the offset is the camera's distance
        normal, offset_mm = [-value for value in normal], -offset_mm
    return (normal[0], normal[1], normal[2]), offset_mm


def fit_plane(points_mm: Iterable[Sequence[float]]) -> Plane | None:
    """Least-squares plane through the points: (unit normal, offset_mm), or None for fewer than MIN_PLANE_POINTS
    points or a set without a plane (one place, one line). Points farther than TRIM_RMS times the RMS from the
    first plane (a stray object, a flying pixel at an edge) are dropped and the plane is fitted again."""
    points = [(float(p[0]), float(p[1]), float(p[2])) for p in points_mm]
    points = [p for p in points if all(math.isfinite(value) for value in p)]
    if len(points) < MIN_PLANE_POINTS:
        return None
    plane = _fit(points)
    if plane is None:
        return None
    limit_mm = max(TRIM_RMS * (rms_mm(points, plane) or 0.0), TRIM_FLOOR_MM)
    kept = [p for p in points if abs(height_mm(p, plane)) <= limit_mm]
    if len(kept) == len(points) or len(kept) < MIN_PLANE_POINTS:
        return plane
    return _fit(kept) or plane


def height_mm(point: Sequence[float], plane: Plane) -> float:
    """How far the point lies above the plane, positive towards the camera."""
    normal, offset_mm = plane
    return offset_mm - _dot(normal, point)


def rms_mm(points: Sequence[Sequence[float]], plane: Plane) -> float | None:
    """Root mean square distance of the points from the plane, or None without points."""
    if not points:
        return None
    return math.sqrt(sum(height_mm(point, plane) ** 2 for point in points) / len(points))


def camera_height_mm(plane: Plane) -> float:
    """Distance of the camera (its optical centre) from the plane."""
    return plane[1]


def percentile(values: Iterable[float], q: float) -> float | None:
    """The q-th percentile (0 to 100) with linear interpolation between the nearest ranks, or None without values."""
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    rank = (len(ordered) - 1) * min(max(float(q), 0.0), 100.0) / 100.0
    low = math.floor(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def one_decimal(value: Any) -> float | None:
    """A Python float with 1 decimal for the JSON reply, None for a missing or non-finite value."""
    if value is None:
        return None
    number = float(value)
    return round(number, 1) if math.isfinite(number) else None


def quality(valid_pct: float | None, rms_mm: float | None, camera_height_mm: float | None,
            min_valid_pct: float, max_rms_mm: float) -> dict[str, Any]:
    """OK when enough of the pick area has a depth value and the belt lies flat in the depth picture, else WARN.
    The limits are compared with the numbers as the screen shows them (1 decimal)."""
    shown = {"valid_pct": one_decimal(valid_pct), "plane_rms_mm": one_decimal(rms_mm),
             "camera_height_mm": one_decimal(camera_height_mm)}
    problems = []
    if shown["valid_pct"] is None:
        problems.append("no depth sample in the pick area")
    elif shown["valid_pct"] < float(min_valid_pct):
        problems.append(f"only {shown['valid_pct']} % of the pick area has a depth value "
                        f"(camera.depth_quality_min_valid_pct is {float(min_valid_pct):g} %)")
    if shown["plane_rms_mm"] is None:
        problems.append("no plane through the object belt (too few depth values)")
    elif shown["plane_rms_mm"] > float(max_rms_mm):
        problems.append(f"the object belt is not flat in the depth picture: plane RMS {shown['plane_rms_mm']} mm "
                        f"(camera.depth_quality_max_rms_mm is {float(max_rms_mm):g} mm)")
    return {"state": "WARN" if problems else "OK", **shown, "note": "; ".join(problems)}


def quality_unknown(note: str) -> dict[str, Any]:
    """The depth check could not run: why, in one line."""
    return {"state": "UNKNOWN", "valid_pct": None, "plane_rms_mm": None, "camera_height_mm": None, "note": note}
