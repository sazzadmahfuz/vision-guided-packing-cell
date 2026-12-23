"""One 3D calibration of the D435 to a robot (Choton's calib3d_m1.json or calib3d_nova.json). Read-only.

The file is made at the lab with notebooks/week-06/Choton/code/21_realsense_calibrate.py: robot point =
R x camera point + t, in mm. This check reads the file and judges it against the limits of Choton's
Calibration_guide.md (v2.calib3d_* in live_config.json). It opens no camera and no robot.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..adapters.choton import read_json
from ..status import FAIL, OK, WARN, CheckResult

ROTATION_TOLERANCE = 0.01  # a rotation matrix has unit rows at right angles; a file edited by hand may not
TWO_HEIGHTS_MM = 20.0  # crosses on the belt and on top of a box differ by more than this in robot z
ONE_HEIGHT = "all crosses at one height, the guide asks for 2 on top of a box"
ONE_HEIGHT_MARK = "every reading of the tool's mark at one height (the arm keeps its travel height): places at belt height are worked out from above"
HOW = "21_realsense_calibrate.py --robot {key} in notebooks/week-06/Choton/code (Calibration_guide.md)"


def _numbers(value: Any, count: int) -> bool:
    return isinstance(value, list) and len(value) == count and all(
        isinstance(one, (int, float)) and not isinstance(one, bool) and math.isfinite(one) for one in value)


def rotation_problem(matrix: Any) -> str:
    """'' when matrix is a 3 x 3 rotation (no mirror); otherwise why not."""
    if not (isinstance(matrix, list) and len(matrix) == 3 and all(_numbers(row, 3) for row in matrix)):
        return "no 3 x 3 matrix 'R'"
    for a in range(3):
        for b in range(a, 3):
            dot = sum(matrix[a][k] * matrix[b][k] for k in range(3))
            if abs(dot - (1.0 if a == b else 0.0)) > ROTATION_TOLERANCE:
                return "'R' is not a rotation (its rows are not unit vectors at right angles)"
    (a, b, c), (d, e, f), (g, h, i) = matrix
    if a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g) < 0:
        return "'R' is a mirror image, not a rotation"
    return ""


class Calibration3DCheck:
    kind = "file"  # a file on this PC, not a device

    def __init__(self, robot_key: str, robot_name: str, path: Path | None, interval_s: float, goal_mm: float, redo_mm: float,
                 crosses_min: int) -> None:
        self.id = f"calib3d_{robot_key}"
        self.name = f"3D calibration D435 to the {robot_name} (calib3d_{robot_key}.json)"
        self.robot_key = robot_key
        self.path = path
        self.interval_s = interval_s
        self.goal_mm, self.redo_mm, self.crosses_min = goal_mm, redo_mm, crosses_min

    def run(self) -> CheckResult:
        how = HOW.format(key=self.robot_key)
        if self.path is None or not self.path.is_file():
            return CheckResult(FAIL, f"not calibrated yet: {self.path} does not exist. Make it at the lab with {how}",
                               data={"reason": "no file"})
        try:
            calibration = read_json(self.path)
        except (OSError, ValueError) as error:
            return CheckResult(FAIL, f"calibration file does not parse: {error}")
        if not isinstance(calibration, dict):
            return CheckResult(FAIL, "calibration file is not a JSON object")
        problem = rotation_problem(calibration.get("R")) or ("" if _numbers(calibration.get("t"), 3) else "no shift 't' of 3 numbers")
        if problem:
            return CheckResult(FAIL, f"calibration file: {problem}")
        points = calibration.get("robot_points_mm")
        points = points if isinstance(points, list) and all(_numbers(point, 3) for point in points) else []
        heights = [point[2] for point in points]
        mean, worst = calibration.get("mean_error_mm"), calibration.get("max_error_mm")
        data = {"created": calibration.get("created"), "robot": calibration.get("robot"), "mean_error_mm": mean, "max_error_mm": worst,
                "crosses": len(points), "height_span_mm": round(max(heights) - min(heights), 1) if heights else None}
        if not isinstance(mean, (int, float)) or isinstance(mean, bool):
            return CheckResult(FAIL, "calibration file has no mean_error_mm", data=data)
        worst_text = f", worst cross {worst:.1f} mm" if isinstance(worst, (int, float)) else ""
        detail = f"created {data['created']}, mean error {mean:.2f} mm{worst_text}, {data['crosses']} crosses"
        if calibration.get("robot") not in (None, self.robot_key):
            return CheckResult(FAIL, f"this file was made for robot {calibration.get('robot')!r}, not {self.robot_key!r}: {detail}", data=data)
        if mean > self.redo_mm:
            return CheckResult(FAIL, f"mean error above {self.redo_mm:g} mm: make it again with {how}. {detail}", data=data)
        warnings = []
        if mean > self.goal_mm:
            warnings.append(f"mean error above the goal of {self.goal_mm:g} mm")
        if len(points) < self.crosses_min:
            warnings.append(f"only {len(points)} crosses, the guide asks for {self.crosses_min} or more")
        if data["height_span_mm"] is not None and data["height_span_mm"] < TWO_HEIGHTS_MM:
            warnings.append(ONE_HEIGHT_MARK if calibration.get("tool_mark") else ONE_HEIGHT)
        if warnings:
            return CheckResult(WARN, f"{'; '.join(warnings)}: {detail}", data=data)
        return CheckResult(OK, detail, data=data)
