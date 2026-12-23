"""Places, sizes and directions on a level plane at a taught height.

Asked for on 14 Dec 2026 (the user, after runs 20261214_182711 and 182854: "still both card and lid error few mm").
Measured on the pictures those runs kept (testing/step_pictures/20261214_182744 to 182954):

- The depth picture read the flat card at z = 95 to 97 mm where it lies at 82 (taught), and the blue lid at 108 where it
  lies at 100. A place is the point of a line of sight at a height, so each mm of height moves it 0.3 mm (the card) to
  0.8 mm (a box at the M1 Pro's stop): the card was picked 4 mm beside its middle for that reason alone.
- The camera looks 6.5 deg off the vertical (the M1 Pro's calibration of that day). Lines that are parallel on the cell
  lean toward one another in the picture: a box standing square reads 4 deg at the M1 Pro's stop, its lid 3 deg, a card
  on Belt B 2 deg. A direction read in the picture carried that lean into every turn.

Both go away when a thing's own points are taken where their lines of sight meet the level plane at its height, and
that height is the taught one (the rule of this cell: heights only from taught settings, never from the camera). On
that plane a rectangle is a rectangle: its middle, its sides and its direction are measured in mm.

A line of sight starts at the camera's own place in the robot's mm (ctx.eye: the calibration's shift) and passes through
the point ctx.locate gives for a picture point, whatever depth that point was given. Standard library only.
"""

from __future__ import annotations

import math
from typing import Any

Flat = tuple[tuple[float, float], float, tuple[float, float]]  # (middle x, y), where the long side points (deg, -90 to 90), (long, short) mm


def camera_eye(ctx: Any, robot: str) -> Any:
    """The camera's place in this robot's mm, or None (no calibration, or a run built without it)."""
    eye = getattr(ctx, "eye", None)
    return eye(robot) if callable(eye) else None


def on_level(eye: Any, point: Any, z_mm: float) -> list[float] | None:
    """Where the line of sight from the camera through `point` meets the level plane at z_mm."""
    if eye is None or point is None or abs(point[2] - eye[2]) < 1e-6:
        return None
    along = (float(z_mm) - eye[2]) / (point[2] - eye[2])
    return [eye[0] + along * (point[0] - eye[0]), eye[1] + along * (point[1] - eye[1]), float(z_mm)]


def level_points(ctx: Any, robot: str, frame: Any, found: dict[str, Any], picture_points: Any, z_mm: float) -> list[list[float]] | None:
    """These picture points (u, v) of one thing, each on the level plane at z_mm, in the robot's mm; None when the
    camera's place is not known or one of them gets no place."""
    eye = camera_eye(ctx, robot)
    if eye is None or not picture_points or getattr(ctx, "locate", None) is None:
        return None
    ends = [{**found, "u": float(u), "v": float(v), "as_point": True} for u, v in picture_points]
    points = ctx.locate(robot, frame, ends)
    if len(points) != len(ends):
        return None
    level = [on_level(eye, point, z_mm) for point in points]
    return None if any(point is None for point in level) else level


def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The corners of the smallest convex shape round the points, in order (monotone chain)."""
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def half(rows: list[tuple[float, float]]) -> list[tuple[float, float]]:
        chain: list[tuple[float, float]] = []
        for point in rows:
            while len(chain) >= 2 and ((chain[-1][0] - chain[-2][0]) * (point[1] - chain[-2][1])
                                       - (chain[-1][1] - chain[-2][1]) * (point[0] - chain[-2][0])) <= 0:
                chain.pop()
            chain.append(point)
        return chain[:-1]

    return half(points) + half(points[::-1])


def rectangle(points: Any) -> Flat | None:
    """The smallest rectangle round these points of one level plane: its middle, the direction of its long side and
    its sides. One of its sides lies along a side of the points' convex shape; all of those are tried."""
    hull = _hull([(float(point[0]), float(point[1])) for point in points])
    if len(hull) < 3:
        return None
    best = None
    for index, start in enumerate(hull):
        end = hull[(index + 1) % len(hull)]
        length = math.dist(start, end)
        if length < 1e-6:
            continue
        ax, ay = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        along = [point[0] * ax + point[1] * ay for point in hull]
        across = [-point[0] * ay + point[1] * ax for point in hull]
        width, height = max(along) - min(along), max(across) - min(across)
        if best is None or width * height < best[0]:
            mid_a, mid_c = (max(along) + min(along)) / 2.0, (max(across) + min(across)) / 2.0
            turn = math.degrees(math.atan2(ay, ax)) + (0.0 if width >= height else 90.0)
            turn = (turn + 90.0) % 180.0 - 90.0
            best = (width * height, (mid_a * ax - mid_c * ay, mid_a * ay + mid_c * ax), 90.0 if turn == -90.0 else turn, (max(width, height), min(width, height)))
    return None if best is None else best[1:]


def away_from(eye: Any, middle: tuple[float, float], deg: float) -> tuple[float, float]:
    """The unit step along a direction (deg in the robot's X/Y) that leads away from the camera, seen from `middle`."""
    step = (math.cos(math.radians(deg)), math.sin(math.radians(deg)))
    return step if step[0] * (middle[0] - eye[0]) + step[1] * (middle[1] - eye[1]) >= 0 else (-step[0], -step[1])
