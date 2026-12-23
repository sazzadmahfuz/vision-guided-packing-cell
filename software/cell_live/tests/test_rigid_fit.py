"""The rigid fit of the Calibration tab (adapters/rigid_fit.py) and the file it gives (control/calibration_files.py).
FIXED TEST DATA: rotations, shifts and points are made here; no camera, no robot, and no number is a measurement."""

import importlib.util
import json
import math
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters import calib3d, rigid_fit  # noqa: E402
from cell_live.checks.calibration3d import Calibration3DCheck, rotation_problem  # noqa: E402
from cell_live.control import calibration_files as files  # noqa: E402
from cell_live.status import OK  # noqa: E402
from cell_live.tests.calibration_fakes import ROTATION, SHIFT  # noqa: E402

CHOTON = Path(__file__).resolve().parents[3] / "vision" / "box_colour"  # the teammate's realsense_lib.py
KEYS = ["robot", "created", "R", "t", "mean_error_mm", "max_error_mm", "intrinsics", "camera_points_mm", "robot_points_mm", "pixels"]
CAMERA = [[-287.4, -196.1, 718.0], [-212.5, -200.0, 718.0], [-150.2, -60.3, 719.0], [-60.0, -180.5, 717.0],
          [30.5, -90.0, 655.0], [95.0, -150.0, 656.0], [140.0, 20.0, 718.0], [-20.0, 60.0, 720.0]]  # two of them on a box
INTRINSICS = {"width_px": 1280, "height_px": 720, "fx_px": 910.77, "fy_px": 909.02, "ppx_px": 647.61, "ppy_px": 366.25}


def moved(point, rotation=ROTATION, shift=SHIFT):
    return [sum(rotation[row][k] * point[k] for k in range(3)) + shift[row] for row in range(3)]


def his_library():
    spec = importlib.util.spec_from_file_location("choton_week6_realsense_lib_fit", CHOTON / "realsense_lib.py")
    his = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(his)  # numpy only: the camera library is optional in his file; read, never changed
    return his


def test_the_fit_recovers_a_known_rotation_and_shift():
    found = rigid_fit.fit(CAMERA, [moved(point) for point in CAMERA])
    for row, wanted in zip(found["R"], ROTATION):
        assert row == pytest.approx(wanted, abs=1e-9)
    assert found["t"] == pytest.approx(SHIFT, abs=1e-6) and rotation_problem(found["R"]) == ""
    assert found["errors_mm"] == pytest.approx([0.0] * 8, abs=1e-6) and found["max_error_mm"] < 1e-6
    assert all(type(value) is float for value in [*found["t"], *found["errors_mm"], found["mean_error_mm"], *found["R"][0]])


def test_the_errors_are_the_distances_the_fit_leaves_and_the_method_is_the_teammates():
    robot = [moved(point) for point in CAMERA]
    robot[2][0] += 6.0  # one careless touch, 6 mm to the side
    robot[5][2] -= 2.5
    found = rigid_fit.fit(CAMERA, robot)
    left = [math.dist(moved(point, found["R"], found["t"]), there) for point, there in zip(CAMERA, robot)]
    assert found["errors_mm"] == pytest.approx(left) and 0.5 < found["mean_error_mm"] < 6.0
    assert found["mean_error_mm"] == pytest.approx(sum(left) / 8) and found["max_error_mm"] == pytest.approx(max(left))
    assert left.index(max(left)) == 2  # the cross that was touched badly has the largest error
    his_r, his_t, his_errors = his_library().fit_rigid(CAMERA, robot)
    assert np.allclose(found["R"], his_r) and np.allclose(found["t"], his_t) and np.allclose(found["errors_mm"], his_errors)


@pytest.mark.parametrize("turn_deg", [0.0, 37.0, 90.0, 143.0, 211.0, 300.0])
def test_crosses_at_one_height_still_give_a_rotation_never_a_mirror_image(turn_deg):
    turn = math.radians(turn_deg)
    rotation = [[math.cos(turn), math.sin(turn), 0.0], [math.sin(turn), -math.cos(turn), 0.0], [0.0, 0.0, -1.0]]
    flat = [[x_mm, y_mm, 700.0] for x_mm, y_mm, _z in CAMERA]
    found = rigid_fit.fit(flat, [moved(point, rotation) for point in flat])
    assert rotation_problem(found["R"]) == "" and found["max_error_mm"] < 1e-6
    for row, wanted in zip(found["R"], rotation):
        assert row == pytest.approx(wanted, abs=1e-9)


def test_too_few_crosses_and_crosses_on_one_line_are_refused_with_a_sentence():
    with pytest.raises(rigid_fit.FitError, match="needs 4 crosses or more, and 3 have a robot position"):
        rigid_fit.fit(CAMERA[:3], [moved(point) for point in CAMERA[:3]])
    line = [[-200.0 + 60.0 * step, 10.0 + 30.0 * step, 700.0 + (step % 2)] for step in range(6)]
    with pytest.raises(rigid_fit.FitError, match="lie on one line"):
        rigid_fit.fit(line, [moved(point) for point in line])
    with pytest.raises(rigid_fit.FitError, match="one camera point and one robot point"):
        rigid_fit.fit(CAMERA, [moved(point) for point in CAMERA[:7]])
    with pytest.raises(rigid_fit.FitError, match="not a number"):
        rigid_fit.fit(CAMERA, [[float("nan"), 0.0, 0.0]] * 8)

    def no_numpy():
        raise ImportError("No module named 'numpy'")

    with pytest.raises(rigid_fit.FitError, match="python -m pip install numpy"):
        rigid_fit.fit(CAMERA, CAMERA, numpy_loader=no_numpy)


def crosses(robot):
    return [{"u": 100 + 10 * number, "v": 50 + number, "depth_mm": point[2], "camera_mm": list(point), "robot_mm": list(there)}
            for number, (point, there) in enumerate(zip(CAMERA, robot))]


def test_a_saved_file_has_the_teammates_format_and_loads_to_the_same_robot_points(tmp_path):
    robot = [moved(point) for point in CAMERA]
    robot[1][1] += 1.5
    found = rigid_fit.fit(CAMERA, robot)
    content = files.file_content("m1", found, INTRINSICS, crosses(robot))
    path = files.write_file(tmp_path, "m1", content)
    assert path == tmp_path / "calib3d_m1.json" and list(json.loads(path.read_text(encoding="utf-8"))) == KEYS
    loaded = calib3d.load(path)
    assert loaded == content and loaded["robot"] == "m1" and loaded["pixels"][0] == [100, 50]
    assert loaded["intrinsics"] == {"width": 1280, "height": 720, "fx": 910.77, "fy": 909.02, "cx": 647.61, "cy": 366.25}
    assert calib3d.other_camera(loaded, INTRINSICS) == ""  # the console takes it as made with this camera
    his = his_library()
    for point, there, error_mm in zip(CAMERA, robot, found["errors_mm"]):
        again = calib3d.robot_point(loaded, point)  # what the console works out from the file
        assert again == [round(value, 1) for value in moved(point, found["R"], found["t"])]  # the fit's own numbers
        assert math.dist(again, there) == pytest.approx(error_mm, abs=0.1)
        assert again == pytest.approx(list(his.cam_to_robot(his.load_calib(str(path)), point)), abs=0.06)  # his reader agrees
    row = Calibration3DCheck("m1", "M1 Pro", path, 30.0, goal_mm=2.0, redo_mm=3.0, crosses_min=6).run()
    assert row.state == OK and row.data["crosses"] == 8 and row.data["mean_error_mm"] == found["mean_error_mm"]


def test_the_file_before_is_kept_as_previous_and_a_second_press_does_not_lose_it(tmp_path):
    robot = [moved(point) for point in CAMERA]
    first = files.file_content("nova", rigid_fit.fit(CAMERA, robot), INTRINSICS, crosses(robot))
    files.write_file(tmp_path, "nova", first)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["calib3d_nova.json"]
    robot[0][0] += 2.0
    second = files.file_content("nova", rigid_fit.fit(CAMERA, robot), INTRINSICS, crosses(robot))
    files.write_file(tmp_path, "nova", second)
    files.write_file(tmp_path, "nova", {**second, "created": "2026-12-11 09:00:00"})  # Save and use pressed once more
    assert sorted(path.name for path in tmp_path.iterdir()) == ["calib3d_nova.json", "calib3d_nova_previous.json"]
    assert calib3d.load(tmp_path / "calib3d_nova_previous.json") == first
    assert calib3d.load(tmp_path / "calib3d_nova.json")["created"] == "2026-12-11 09:00:00"


def test_the_lamp_of_a_fit_follows_the_rules_of_the_calibration_row():
    def judged(mean_mm, points=8, flat=False):
        heights = [80.0] * points if flat else [80.0, 120.0] * (points // 2)
        return files.judge({"mean_error_mm": mean_mm, "max_error_mm": mean_mm + 1.0}, [[0.0, 0.0, z_mm] for z_mm in heights], None)

    assert judged(2.0)["state"] == "OK" and "within the goal of 2 mm" in judged(1.2)["words"]
    assert judged(2.01)["state"] == "WARN" and judged(3.0)["state"] == "WARN" and "It can be used" in judged(3.0)["words"]
    assert judged(3.01)["state"] == "FAIL" and "cannot be saved" in judged(3.01)["words"]
    assert judged(1.0, points=4) == {"state": "WARN", "notes": ["only 4 crosses, the guide asks for 6 or more"],
                                     "words": "mean error 1.00 mm, worst cross 2.00 mm, 4 crosses: within the goal of 2 mm"}
    assert judged(1.0, flat=True)["notes"] == ["all crosses at one height, the guide asks for 2 on top of a box"]
    assert files.limits(None) == (2.0, 3.0, 6)
