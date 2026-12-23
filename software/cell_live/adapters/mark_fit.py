"""The 3D calibration from a mark the robot carries: the camera's rotation and shift AND where the mark sits on the tool.

A pair is the camera's point of the mark and the robot's own reading of its tool tip. The mark is not at the tip:
it sits `offset` away from it, fixed to a part of the robot that turns (`turn`, a rotation the robot reports). So

    R x camera point + t = tool tip + turn x offset        (a touched tape cross: no turn, the tip itself)

R, t and the offset are found together. The offset can only be told from the shift where the turns differ between
the readings: a SCARA turns about the vertical only, so the mark's HEIGHT above its tip shows only against a cross
the tip touched. An offset known from an earlier calibration can be given instead. numpy is imported when asked for.

Angle conventions, checked where a reading existed: the Nova 2 reports rx, ry, rz with tool = Rz(rz) Ry(ry) Rx(rx)
(its park reading of 8 Dec 2026, joints and pose in live_config.json, agrees to 0.1 deg). The M1 Pro's r is its
tool's angle about the vertical. Which part carries the mark is tried both ways and the better fit is kept.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .rigid_fit import MIN_PAIRS, FitError, fit as rigid_fit, load_numpy

MIN_MARK_READINGS = 6  # to find the offset too; with a known offset MIN_PAIRS readings are enough
OFFSET_SD_LIMIT_MM = 3.0  # SETTING: an offset known worse than this (1 standard deviation) is not used
NOISE_FLOOR_MM = 0.5  # the readings are never taken as better than this when the offset's uncertainty is judged
Rows = list[list[float]]


def rz(deg: float) -> Rows:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def _times(one: Rows, other: Rows) -> Rows:
    return [[sum(one[row][k] * other[k][column] for k in range(3)) for column in range(3)] for row in range(3)]


def euler(rx_deg: float, ry_deg: float, rz_deg: float) -> Rows:
    """Rz(rz) Ry(ry) Rx(rx), the Nova 2's tool direction from the angles it reports."""
    cy, sy, cx, sx = (f(math.radians(a)) for a in (ry_deg, rx_deg) for f in (math.cos, math.sin))
    return _times(rz(rz_deg), _times([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]))


def turns(robot_key: str, pose: list[float], joints: list[Any]) -> dict[str, Rows]:
    """The turn of each part that may carry the mark, by name, from one reading of the robot."""
    known = [value for value in joints if value is not None]
    if robot_key == "nova":
        tool = euler(*pose[3:6])
        return {"tool": tool, **({"wrist": _times(tool, rz(-known[5]))} if len(known) >= 6 else {})}
    return {"tool": rz(pose[3]), **({"forearm": rz(known[0] + known[1])} if len(known) >= 2 else {})}


def fit(camera_mm: Rows, tool_mm: Rows, turn_of: list[Rows | None], known_offset_mm: list[float] | None = None,
        numpy_loader: Callable[[], Any] = load_numpy) -> dict[str, Any]:
    """rigid_fit's result plus "offset_mm" (None without a mark reading), "offset_sd_mm" (its largest standard
    deviation when it was found here, else None) and "robot_points_mm" (where each camera point lies for the robot)."""
    marks = [turn is not None for turn in turn_of]
    if not any(marks):
        return {**rigid_fit(camera_mm, tool_mm, numpy_loader), "offset_mm": None, "offset_sd_mm": None, "robot_points_mm": [list(p) for p in tool_mm]}
    np = numpy_loader()
    camera, tool = np.asarray(camera_mm, dtype=float), np.asarray(tool_mm, dtype=float)
    turn = np.array([one if one is not None else np.zeros((3, 3)) for one in turn_of], dtype=float)
    count = len(camera)
    if known_offset_mm is not None:
        offset, sd_mm = np.asarray(known_offset_mm, dtype=float), None
        result = rigid_fit(camera, tool + turn @ offset, numpy_loader)
    else:
        if count < MIN_MARK_READINGS:
            raise FitError(f"{MIN_MARK_READINGS} readings or more are needed to find where the mark sits on the tool, and {count} are taken")
        offset, design = np.zeros(3), np.concatenate([np.tile(np.eye(3), (count, 1)), -turn.reshape(-1, 3)], axis=1)
        if np.linalg.matrix_rank(design, tol=1e-6 * math.sqrt(count)) < 6:
            raise FitError("where the mark sits on the tool cannot be told from these readings: the tool had the same direction in all "
                           "of them, or (a robot that only turns about the vertical) no cross was touched with the tip for the height. "
                           "Turn the tool between the readings and touch one tape cross with the tip")
        for _round in range(200):
            result = rigid_fit(camera, tool + turn @ offset, numpy_loader)
            rotation = np.asarray(result["R"])
            solved = np.linalg.lstsq(design, (tool - camera @ rotation.T).reshape(-1), rcond=None)[0]
            moved, offset = float(np.linalg.norm(solved[3:] - offset)), solved[3:]
            if moved < 1e-7:
                break
        result = rigid_fit(camera, tool + turn @ offset, numpy_loader)
        left = np.asarray(result["errors_mm"])
        noise_mm = max(NOISE_FLOOR_MM, math.sqrt(float(left @ left) / max(1, 3 * count - 9)))
        sd_mm = noise_mm * math.sqrt(float(np.linalg.inv(design.T @ design)[3:, 3:].diagonal().max()))
        if sd_mm > OFFSET_SD_LIMIT_MM:
            raise FitError(f"where the mark sits on the tool is known only to {sd_mm:.1f} mm from these readings (limit "
                           f"{OFFSET_SD_LIMIT_MM:g} mm): take more readings with the tool turned further between them")
    return {**result, "offset_mm": [float(value) for value in offset], "offset_sd_mm": sd_mm,
            "robot_points_mm": [[float(value) for value in row] for row in tool + turn @ offset]}


def best(camera_mm: Rows, tool_mm: Rows, turns_of: list[dict[str, Rows] | None], known: dict[str, Any] | None = None,
         numpy_loader: Callable[[], Any] = load_numpy) -> dict[str, Any]:
    """fit() for each part that may carry the mark; the one with the smallest mean error, with "mark_on" = its name
    and "offset_from" = "these readings" or "the calibration in use". known: {"mark_on", "offset_mm"} of an earlier
    calibration, used when the readings alone do not tell the offset."""
    names = sorted({name for one in turns_of if one for name in one})
    if not names:
        return {**fit(camera_mm, tool_mm, [None] * len(camera_mm), None, numpy_loader), "mark_on": None, "offset_from": None}
    if len(camera_mm) < MIN_PAIRS:
        raise FitError(f"the fit needs {MIN_PAIRS} readings or more, and {len(camera_mm)} are taken")
    found, problems = [], []
    for name in names:
        turn_of = [None if one is None else one.get(name) for one in turns_of]
        if any(one is not None and turn is None for one, turn in zip(turns_of, turn_of)):
            continue  # a reading without this part's angle
        try:
            found.append({**fit(camera_mm, tool_mm, turn_of, None, numpy_loader), "mark_on": name, "offset_from": "these readings"})
        except FitError as error:
            problems.append(str(error))
            if known and known.get("mark_on") == name and known.get("offset_mm") is not None:
                found.append({**fit(camera_mm, tool_mm, turn_of, known["offset_mm"], numpy_loader), "mark_on": name,
                              "offset_from": "the calibration in use"})
    if not found:
        raise FitError(problems[0] if problems else "no reading has the angles of the part that carries the mark")
    return min(found, key=lambda one: (one["offset_from"] != "these readings", one["mean_error_mm"]))
