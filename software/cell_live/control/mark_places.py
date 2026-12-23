"""Where an arm carries its printed mark in the calibration drive (control/v2_mark_run.py). Standard library only;
nothing here talks to a robot or a camera.

The places are the ones this arm's tool tip has stood at before: the touched tape crosses and the mark readings of
the calibration in use. They are in the robot's own mm, so the arm needs no calibration to go there, they lie where
the arm works, and the camera saw them when that calibration was made. Only their x and y are used: the arm stays at
its travel height. A place is taken only when the arm may stand there, a checked way leads to it from the place
before (straight, or round the arm's own axis: v2_moves.way) and a checked way leads from it back to the park place.
"""

from __future__ import annotations

import math
from typing import Any

from .states import StepPause
from .v2_moves import way

MAX_PLACES = 10  # SETTING: the Calibration tab takes 12 rows; two stay free for tape crosses touched by hand
MIN_APART_MM = 30.0  # SETTING: two places nearer than this are one place
TURNS_DEG = (0.0, 40.0, -40.0, 20.0, -20.0, 60.0, -60.0, 30.0, -30.0, 50.0)  # SETTING: the tool's turn at each place, from its taught direction


def tip_points(content: Any) -> list[list[float]]:
    """x, y of every place the tool's tip stood at when this calibration file was made; [] when it names none."""
    found = content if isinstance(content, dict) else {}
    rows = found.get("tip_points_mm") or found.get("robot_points_mm") or []
    points = []
    for row in rows:
        try:
            point = [float(row[0]), float(row[1])]
        except (TypeError, ValueError, IndexError):
            continue
        if all(math.isfinite(value) for value in point):
            points.append(point)
    return points


def apart(points: list[list[float]]) -> list[list[float]]:
    kept: list[list[float]] = []
    for point in points:
        if all(math.dist(point, other) >= MIN_APART_MM for other in kept):
            kept.append(point)
    return kept


def tour(points: list[list[float]], start_xy: Any) -> list[list[float]]:
    """The points in the order of a short round: always on to the nearest one that is left."""
    left, now, order = [list(point) for point in points], list(start_xy[:2]), []
    while left:
        nearest = min(left, key=lambda point: math.dist(point, now))
        left.remove(nearest)
        order.append(nearest)
        now = nearest
    return order


def _between(spec: Any, stops: list[list[float]], most: int) -> list[list[float]]:
    """More places while there are fewer than `most`: the middle of the longest straight stretch between two
    neighbours, again and again. A middle lies on a line that is checked already, between two places the camera saw."""
    stops = [list(stop) for stop in stops]
    while len(stops) < most:
        gaps = sorted(((math.dist(stops[index], stops[index + 1]), index) for index in range(len(stops) - 1)), reverse=True)
        for length_mm, index in gaps:
            one, other = stops[index], stops[index + 1]
            middle = [(one[0] + other[0]) / 2.0, (one[1] + other[1]) / 2.0]
            if length_mm < 2 * MIN_APART_MM or spec.way(one, other, "the next place") or not spec.in_reach(middle):
                continue
            try:
                way(spec, middle, spec.park_xy, "its park place")
            except StepPause:
                continue
            stops.insert(index + 1, middle)
            break
        else:
            return stops
    return stops


def plan(spec: Any, points: list[list[float]], most: int = MAX_PLACES) -> tuple[list[dict[str, Any]], list[str]]:
    """(the places in the order they are driven, why each other point is left out). spec: the arm's ArmSpec.
    A place: {"number", "x_mm", "y_mm", "turn_deg"}. The round starts and ends at the arm's park place."""
    stops: list[list[float]] = []
    left_out: list[str] = []
    now = [float(spec.park_xy[0]), float(spec.park_xy[1])]
    for point in tour(apart(points), now):
        words = f"({point[0]:.0f}, {point[1]:.0f})"
        if len(stops) >= most:
            left_out.append(f"{words}: {most} places are enough")
            continue
        if not spec.in_reach(point):
            left_out.append(f"{words}: outside what the {spec.name} may reach")
            continue
        try:
            way(spec, now, point, f"the place {words}")
            way(spec, point, spec.park_xy, "its park place")
        except StepPause as refused:
            left_out.append(f"{words}: {refused.detail}")
            continue
        stops.append(point)
        now = point
    places = [{"number": number, "x_mm": stop[0], "y_mm": stop[1], "turn_deg": TURNS_DEG[(number - 1) % len(TURNS_DEG)]}
              for number, stop in enumerate(_between(spec, stops, most) if len(stops) >= 2 else stops, 1)]
    return places, left_out
