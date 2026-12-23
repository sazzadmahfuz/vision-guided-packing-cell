"""The mark on the tool in the Calibration tab: one press gives a complete pair, the fit finds where the mark sits,
and the file keeps it. Robots and camera are stand-ins; the detector is one too, except in the last tests."""

import json
import math
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from cell_live import calibration_routes  # noqa: E402
from cell_live.adapters import mark_fit, tool_mark  # noqa: E402
from cell_live.adapters.tool_mark import MARK_CELLS, MARK_IDS, MARK_SIDE_MM, NoMark  # noqa: E402
from cell_live.control import calibration_files as files  # noqa: E402
from cell_live.control.calibration_view import state  # noqa: E402
from cell_live.tests.calibration_fakes import BELT_MM, Backend, robot_point  # noqa: E402

OFFSET = [30.0, -12.0, 85.0]  # the mark from the tool's tip, turning with the tool
PLACES = [(20.3, 20.7), (60.2, 25.1), (40.5, 60.4), (70.9, 80.2), (125.4, 70.6), (150.2, 100.3), (90.6, 100.8), (80.1, 40.9)]
FX_PX = 610.5  # the stand-in camera's (test_realsense_depth.py)


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "CALIBRATION_DIR", tmp_path / "never_the_real_folder")
    one = Backend(tmp_path)
    yield one
    one.calibration.let_go("end of the test")


def show_mark(one, place, turn_deg, side_mm=MARK_SIDE_MM):
    """The tool stands so that its mark is seen at this picture place, the tool turned to turn_deg; the stand-in
    detector reports the mark there."""
    mark = robot_point(*place)
    carried = [sum(mark_fit.rz(turn_deg)[row][k] * OFFSET[k] for k in range(3)) for row in range(3)]
    one.m1_net.pose = [*(mark[k] - carried[k] for k in range(3)), turn_deg, 0.0, 0.0]

    def find(frame, mark_id, cv2):
        assert mark_id == MARK_IDS["m1"] and frame is one.vision.frame
        return {"u": place[0], "v": place[1], "side_px": side_mm * FX_PX / BELT_MM, "corners": []}

    one.calibration.find_mark = find


def test_readings_of_the_mark_and_one_touched_cross_give_the_calibration_and_the_marks_place(backend, tmp_path):
    session = backend.calibration
    assert session.read_mark()["message"] == "connect the robot first: the mark is read while this tab holds the robot"
    assert session.choose("m1")["ok"] and session.hold(True)["ok"] and session.freeze()["ok"] and session.add_cross(110, 95)["ok"]
    for number, place in enumerate(PLACES[:7], 2):
        show_mark(backend, place, 45.0 * number)
        reply = session.read_mark()
        assert reply["ok"] and reply["message"].startswith(f"reading {number}: the mark at ({place[0]:.1f}, {place[1]:.1f}), 700 mm from the camera"), reply
    now = state(session)
    assert now["fit"] is None and "no cross was touched with the tip for the height" in now["fit_problem"] and now["current"] == 1
    assert [row["mark"] for row in now["crosses"]] == [False] + [True] * 7 and now["mark"] == {"id": 11, "side_mm": 40.0}
    assert session.record(2)["message"] == "2 is a reading of the mark: take it out and read the mark again"
    backend.m1_net.pose = [*robot_point(110, 95), 10.0, 0.0, 0.0]  # the tip on the tape cross
    assert session.record()["ok"]
    fit = session.work.fit
    assert fit["offset_mm"] == pytest.approx(OFFSET, abs=0.02) and fit["mark_on"] == "tool" and fit["max_error_mm"] < 0.05
    now = state(session)
    assert now["fit"]["mark_words"].startswith("The mark sits 30.0, -12.0, 85.0 mm from the tool's tip and turns with the tool (from these readings, known to ")
    assert now["steps"][4] == {"id": "touch", "open": True, "done": True} and now["result"]["can_save"]
    assert backend.sent("m1") == ["ClearError()", "EnableRobot()", "StartDrag()"]  # reading the mark sends nothing

    assert session.save()["ok"], session.message
    saved = json.loads((tmp_path / "calibration" / "calib3d_m1.json").read_text(encoding="utf-8"))
    assert saved["tool_mark"] == {"id": 11, "side_mm": 40.0, "mark_on": "tool", "offset_mm": fit["offset_mm"], "offset_from": "these readings", "readings": 7}
    assert saved["robot_points_mm"][1] == pytest.approx(robot_point(*PLACES[0]), abs=0.05)  # where the mark was, not the tip
    assert saved["pixels"][1] == [20.3, 20.7] and saved["robot_points_mm"][0] == pytest.approx(robot_point(110, 95), abs=0.01)
    config = SimpleNamespace(path_value=lambda section, key: tmp_path / "calibration" / "calib3d_m1.json")
    assert files.saved_mark(config, "m1") == saved["tool_mark"] and files.saved_mark(SimpleNamespace(), "m1") is None


def test_with_the_marks_place_known_from_the_calibration_in_use_four_readings_in_one_direction_are_enough(backend, monkeypatch):
    monkeypatch.setattr(files, "saved_mark", lambda config, key: {"mark_on": "tool", "offset_mm": OFFSET})
    session = backend.calibration
    assert session.choose("m1")["ok"] and session.hold(True)["ok"]
    for place in PLACES[:4]:
        show_mark(backend, place, -70.4)  # the direction of every run: nothing turns
        assert session.read_mark()["ok"], session.message
    fit = session.work.fit
    assert fit["offset_from"] == "the calibration in use" and fit["offset_mm"] == OFFSET and fit["max_error_mm"] < 0.05
    assert state(session)["picture"]["number"] == 1  # the first reading's picture is the one shown
    assert "(from the calibration in use)" in state(session)["fit"]["mark_words"]


def test_a_reading_is_refused_when_the_arm_moves_the_code_has_another_size_or_nothing_is_found(backend):
    session = backend.calibration
    assert session.choose("m1")["ok"] and session.hold(True)["ok"]
    show_mark(backend, PLACES[0], 0.0, side_mm=20.0)
    assert session.read_mark()["message"].startswith("the code found measures 20 mm, the tool's mark is printed 40 mm wide")
    show_mark(backend, PLACES[0], 0.0)
    still = session.find_mark

    def pushed(frame, mark_id, cv2):
        backend.m1_net.pose = [backend.m1_net.pose[0] + 3.0, *backend.m1_net.pose[1:]]
        return still(frame, mark_id, cv2)

    session.find_mark = pushed
    assert session.read_mark()["message"] == "the M1 Pro moved while the camera took its picture: it must stand still for a reading"
    session.find_mark = lambda frame, mark_id, cv2: (_ for _ in ()).throw(NoMark("mark 11 is not in the camera picture"))
    assert session.read_mark() == {"ok": False, "message": "mark 11 is not in the camera picture"}
    show_mark(backend, (10.0, 105.0), 0.0)  # the corner of the stand-in picture that has no depth
    assert session.read_mark()["message"].startswith("the camera measured no distance at the mark")
    show_mark(backend, PLACES[0], 0.0)
    assert session.read_mark()["ok"]
    assert session.read_mark()["message"] == "the mark stands where it stood for reading 1: move or turn the tool first"
    show_mark(backend, PLACES[0], 90.0)  # the same place with the tool turned is a new reading
    assert session.read_mark()["ok"] and state(session)["crosses"][1]["mark"]
    assert "mark" in calibration_routes.ACTIONS and not session.work.crosses[0]["turns"] == session.work.crosses[1]["turns"]


def drawn(mark_id, cell_px=8, turn_deg=20.0, middle=(131.3, 88.6), size=(260, 180)):
    """A grey picture with the printed code in it, turned, its middle at `middle`."""
    cv2 = pytest.importorskip("cv2")
    cells = np.array([[205 if cell == "1" else 45 for cell in row] for row in MARK_CELLS[mark_id]], dtype=np.uint8)
    sheet = np.full((10 * cell_px, 10 * cell_px), 205, dtype=np.uint8)
    sheet[2 * cell_px:8 * cell_px, 2 * cell_px:8 * cell_px] = np.kron(cells, np.ones((cell_px, cell_px), dtype=np.uint8))
    centre = 5 * cell_px - 0.5  # a picture place is the middle of its pixel: the sheet's middle lies between two pixels
    matrix = cv2.getRotationMatrix2D((centre, centre), turn_deg, 1.0)
    matrix[:, 2] += (middle[0] - centre, middle[1] - centre)
    picture = cv2.warpAffine(sheet, matrix, size, flags=cv2.INTER_LINEAR, borderValue=120)
    return cv2, cv2.cvtColor(picture, cv2.COLOR_GRAY2BGR)


@pytest.mark.parametrize("robot", ["m1", "nova"])
def test_the_real_detector_finds_each_robots_printed_code_and_its_middle(robot):
    cv2, picture = drawn(MARK_IDS[robot])
    aruco = cv2.aruco
    bits = aruco.generateImageMarker(aruco.getPredefinedDictionary(aruco.DICT_4X4_50), MARK_IDS[robot], 6)
    assert tuple("".join("1" if value > 127 else "0" for value in row) for row in bits) == MARK_CELLS[MARK_IDS[robot]]
    found = tool_mark.find(picture, MARK_IDS[robot], cv2)
    assert math.hypot(found["u"] - 131.3, found["v"] - 88.6) < 0.5 and found["side_px"] == pytest.approx(48.0, abs=1.0)
    other = MARK_IDS["nova" if robot == "m1" else "m1"]
    with pytest.raises(NoMark, match=f"mark {other} is not in the camera picture .it shows code {MARK_IDS[robot]}, another robot's.: it must lie flat"):
        tool_mark.find(picture, other, cv2)
    with pytest.raises(NoMark, match=f"mark {other} is not in the camera picture: it must lie flat"):  # no code at all
        tool_mark.find(np.full((180, 260, 3), 120, dtype=np.uint8), other, cv2)
    twice = np.concatenate([picture, picture], axis=1)
    with pytest.raises(NoMark, match="in the camera picture 2 times"):
        tool_mark.find(twice, MARK_IDS[robot], cv2)


def test_the_size_check_and_an_opencv_without_the_code_reader():
    assert tool_mark.size_problem(40.0 * FX_PX / 700.0, 700.0, FX_PX) == "" and tool_mark.size_problem(46.0 * FX_PX / 700.0, 700.0, FX_PX) == ""
    assert tool_mark.size_problem(60.0 * FX_PX / 700.0, 700.0, FX_PX).startswith("the code found measures 60 mm")
    with pytest.raises(NoMark, match="cv2.aruco is missing"):
        tool_mark.find(np.zeros((10, 10), dtype=np.uint8), 11, SimpleNamespace())
