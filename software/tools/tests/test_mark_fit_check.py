"""tools/mark_fit_check.py: a calibration fitted from a few crosses, judged on the others. Made-up points only."""

import json
import math

import pytest

pytest.importorskip("numpy")

from tools import mark_fit_check as check  # noqa: E402

TURN = math.radians(30.0)  # the camera looks down (a half turn about x), then 30 deg about the vertical
ROTATION = [[math.cos(TURN), math.sin(TURN), 0.0], [math.sin(TURN), -math.cos(TURN), 0.0], [0.0, 0.0, -1.0]]
SHIFT = [300.0, 50.0, 800.0]
CAMERA = [[-200.0, -100.0, 700.0], [200.0, -100.0, 700.0], [200.0, 150.0, 720.0], [-200.0, 150.0, 720.0], [0.0, 20.0, 710.0], [320.0, 20.0, 710.0]]


def robot_point(camera_mm):
    return [sum(ROTATION[row][k] * camera_mm[k] for k in range(3)) + SHIFT[row] for row in range(3)]


def test_outline_area_and_inside():
    square = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    outline = check.hull(square + [(50.0, 50.0), (100.0, 0.0)])
    assert sorted(outline) == sorted(square) and check.area_mm2(outline) == pytest.approx(10000.0)
    assert check.inside(outline, (50.0, 50.0)) and check.inside(outline, (0.0, 30.0)) and not check.inside(outline, (101.0, 50.0))
    assert check.hull([(0.0, 0.0), (1.0, 1.0)]) == [(0.0, 0.0), (1.0, 1.0)] and not check.inside([(0.0, 0.0), (1.0, 1.0)], (0.5, 0.5))
    assert check.area_mm2(check.hull([(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)])) == 0.0  # three on one line span nothing


def test_exact_points_give_no_error_and_each_other_cross_is_inside_or_outside_the_marks():
    robot = [robot_point(point) for point in CAMERA]
    rows = check.leave_out(CAMERA, robot, 4)
    assert 1 <= len(rows) <= 15 and all(len(row["inside"]) + len(row["outside"]) == 2 for row in rows)
    assert max(value for row in rows for value in row["inside"] + row["outside"]) < 1e-6
    corners = next(row for row in rows if row["marks"] == (0, 1, 2, 3))
    assert len(corners["inside"]) == 1 and len(corners["outside"]) == 1  # the 5th lies between the corners, the 6th beyond
    assert corners["area_mm2"] == pytest.approx(400.0 * math.hypot(250.0, 0.0), rel=0.01)


def test_a_cross_touched_three_mm_off_shows_as_three_mm_when_it_is_left_out():
    robot = [robot_point(point) for point in CAMERA]
    robot[4][0] += 3.0
    corners = next(row for row in check.leave_out(CAMERA, robot, 4) if row["marks"] == (0, 1, 2, 3))
    assert corners["inside"] == [pytest.approx(3.0, abs=1e-6)] and corners["outside"][0] < 1e-6


def test_the_report_names_the_file_and_both_kinds_of_crosses(tmp_path, capsys):
    robot = [robot_point(point) for point in CAMERA]
    robot[5][1] += 2.0
    file = tmp_path / "calib3d_m1.json"
    file.write_text(json.dumps({"robot": "m1", "created": "made-up points", "R": ROTATION, "t": SHIFT, "mean_error_mm": 0.5,
                                "camera_points_mm": CAMERA, "robot_points_mm": robot}), encoding="utf-8")
    assert check.main([str(file), str(tmp_path / "none.json")]) == 0
    said = capsys.readouterr().out
    assert said.startswith("REAL crosses of saved calibration files, read only.")
    assert "calib3d_m1.json  (m1, made made-up points, 6 crosses)" in said and "fit from 4 crosses as marks" in said
    assert "crosses between the marks: median" in said and "crosses beyond the marks:" in said and "widest marks: crosses" in said
    assert "none.json: not a 3D calibration file" in said
    few = tmp_path / "few.json"
    few.write_text(json.dumps({"robot": "m1", "created": "x", "R": ROTATION, "t": SHIFT, "camera_points_mm": CAMERA[:4],
                               "robot_points_mm": robot[:4]}), encoding="utf-8")
    assert "only 4 crosses: nothing is left to judge a fit from 4 marks" in "\n".join(check.report(few, 4))
    with pytest.raises(SystemExit):
        check.main([str(file), "--marks", "3"])
