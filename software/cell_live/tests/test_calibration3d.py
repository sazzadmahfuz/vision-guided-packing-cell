"""The two 3D calibrations of the D435 (checks/calibration3d.py), against files written here in the format of
Choton's realsense_lib.save_calib. FIXED TEST DATA: no camera, no robot, and none of these numbers is a measurement."""

import json
import math

import pytest

from cell_live.checks.calibration3d import Calibration3DCheck, rotation_problem
from cell_live.checks.v2_build import calibration3d_checks
from cell_live.live_config import load_live_config
from cell_live.status import FAIL, OK, WARN

TURN = math.radians(30.0)
ROTATION = [[math.cos(TURN), -math.sin(TURN), 0.0], [math.sin(TURN), math.cos(TURN), 0.0], [0.0, 0.0, 1.0]]
BELT_Z, BOX_Z = 62.0, 105.0  # robot z of a cross on a belt and of one on top of a box (made up for the test)
EIGHT = [[250.0 + 20 * n, -100.0 + 15 * n, BOX_Z if n in (2, 5) else BELT_Z] for n in range(8)]


def written(tmp_path, robot="m1", mean=1.2, worst=2.1, points=EIGHT, **changes):
    content = {"robot": robot, "created": "2026-12-04 10:15:00", "R": ROTATION, "t": [310.0, -42.0, 801.0], "mean_error_mm": mean,
               "max_error_mm": worst, "intrinsics": {"width": 1280, "height": 720}, "camera_points_mm": points,
               "robot_points_mm": points, "pixels": [[0, 0]] * len(points), **changes}
    path = tmp_path / f"calib3d_{robot}.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def check(path, robot="m1", name="M1 Pro"):
    return Calibration3DCheck(robot, name, path, 30.0, goal_mm=2.0, redo_mm=3.0, crosses_min=6)


def test_before_the_lab_day_both_calibrations_are_missing_and_the_row_says_how_to_make_them(tmp_path):
    both = calibration3d_checks(load_live_config())
    assert [(one.id, one.name) for one in both] == [
        ("calib3d_m1", "3D calibration D435 to the M1 Pro (calib3d_m1.json)"),
        ("calib3d_nova", "3D calibration D435 to the Nova 2 (calib3d_nova.json)")]
    assert all(one.kind == "file" and one.interval_s == 30.0 and (one.goal_mm, one.redo_mm, one.crosses_min) == (2.0, 3.0, 6) for one in both)
    missing = check(tmp_path / "calib3d_nova.json", "nova", "Nova 2").run()
    assert missing.state == FAIL and missing.detail.startswith("not calibrated yet:") and missing.data == {"reason": "no file"}
    assert "21_realsense_calibrate.py --robot nova in notebooks/week-06/Choton/code (Calibration_guide.md)" in missing.detail


def test_a_calibration_inside_the_guide_is_ok(tmp_path):
    result = check(written(tmp_path)).run()
    assert result.state == OK and result.detail == "created 2026-12-04 10:15:00, mean error 1.20 mm, worst cross 2.1 mm, 8 crosses"
    assert result.data == {"created": "2026-12-04 10:15:00", "robot": "m1", "mean_error_mm": 1.2, "max_error_mm": 2.1, "crosses": 8,
                           "height_span_mm": 43.0}


def test_the_limits_of_the_guide_warn_and_fail(tmp_path):
    above_goal = check(written(tmp_path, mean=2.4)).run()
    assert above_goal.state == WARN and above_goal.detail.startswith("mean error above the goal of 2 mm: created")
    redo = check(written(tmp_path, mean=3.4)).run()
    assert redo.state == FAIL and redo.detail.startswith("mean error above 3 mm: make it again with 21_realsense_calibrate.py --robot m1")
    four_flat = check(written(tmp_path, points=[[250.0 + 30 * n, 10.0 * n, BELT_Z] for n in range(4)])).run()
    assert four_flat.state == WARN and four_flat.data["crosses"] == 4 and four_flat.data["height_span_mm"] == 0.0
    assert four_flat.detail.startswith("only 4 crosses, the guide asks for 6 or more; all crosses at one height, the guide asks for 2 on top of a box:")


def test_a_file_that_cannot_be_a_calibration_fails_with_the_reason(tmp_path):
    other_robot = check(written(tmp_path, robot="nova"), "m1").run()
    assert other_robot.state == FAIL and "made for robot 'nova', not 'm1'" in other_robot.detail
    path = tmp_path / "calib3d_m1.json"
    path.write_text("{not json", encoding="utf-8")
    assert check(path).run().detail.startswith("calibration file does not parse")
    path.write_text("[1, 2]", encoding="utf-8")
    assert check(path).run().detail == "calibration file is not a JSON object"
    assert check(written(tmp_path, t=[1.0, 2.0])).run().detail == "calibration file: no shift 't' of 3 numbers"
    assert check(written(tmp_path, mean=None)).run().detail == "calibration file has no mean_error_mm"
    stretched = [[2.0 * value for value in row] for row in ROTATION]
    assert check(written(tmp_path, R=stretched)).run().state == FAIL


@pytest.mark.parametrize("matrix, words", [
    (ROTATION, ""),
    ([[1, 0], [0, 1]], "no 3 x 3 matrix 'R'"),
    ([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, float("nan")]], "no 3 x 3 matrix 'R'"),
    ([[1.0, 0.2, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], "'R' is not a rotation (its rows are not unit vectors at right angles)"),
    ([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, -1.0]], "'R' is a mirror image, not a rotation"),
])
def test_r_must_be_a_rotation(matrix, words):
    assert rotation_problem(matrix) == words
