"""adapters/mark_fit.py: the camera's rotation and shift together with where the mark sits on the tool. Made-up points."""

import math

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters import mark_fit  # noqa: E402
from cell_live.adapters.rigid_fit import FitError  # noqa: E402

TURN = math.radians(30.0)  # the camera looks down (a half turn about x), then 30 deg about the vertical
ROTATION = [[math.cos(TURN), math.sin(TURN), 0.0], [math.sin(TURN), -math.cos(TURN), 0.0], [0.0, 0.0, -1.0]]
SHIFT = [300.0, 50.0, 800.0]
OFFSET = [30.0, -12.0, 85.0]  # the mark from the tool's tip, in the frame of the part that carries it
TIPS = [[-120.0, 220.0, 90.0], [-60.0, 300.0, 95.0], [60.0, 300.0, 120.0], [140.0, 230.0, 90.0], [150.0, 80.0, 110.0],
        [290.0, 75.0, 92.0], [280.0, 260.0, 130.0], [20.0, 180.0, 100.0]]


def apply(rows, point):
    return [sum(rows[row][k] * point[k] for k in range(3)) for row in range(3)]


def camera_point(robot_point):
    """Where the camera sees a point of the robot: the inverse of robot = ROTATION x camera + SHIFT."""
    moved = [robot_point[k] - SHIFT[k] for k in range(3)]
    return [sum(ROTATION[k][column] * moved[k] for k in range(3)) for column in range(3)]


def readings(turns_of, offset=OFFSET, tips=TIPS):
    camera = [camera_point([tip[k] + (apply(turn, offset)[k] if turn is not None else 0.0) for k in range(3)]) for tip, turn in zip(tips, turns_of)]
    return camera, [list(tip) for tip in tips]


def test_the_angle_conventions():
    assert apply(mark_fit.rz(90.0), [1.0, 0.0, 0.0]) == pytest.approx([0.0, 1.0, 0.0])
    assert apply(mark_fit.euler(180.0, 0.0, 0.0), [0.0, 0.0, 1.0]) == pytest.approx([0.0, 0.0, -1.0])  # the tool points down
    # Rz(rz) Ry(ry) Rx(rx): the turn about x is made first. The other order would give (-1, 0, 0) here.
    assert apply(mark_fit.euler(90.0, 0.0, 90.0), [0.0, 1.0, 0.0]) == pytest.approx([0.0, 0.0, 1.0])
    m1 = mark_fit.turns("m1", [254.0, -156.8, 179.0, -70.4], [-73.4, 83.5, 179.0, -80.5])
    assert m1["tool"] == mark_fit.rz(-70.4) and m1["forearm"] == pytest.approx(np.array(mark_fit.rz(10.1)))
    assert set(mark_fit.turns("m1", [0.0, 0.0, 0.0, 5.0], [None, None, None, None])) == {"tool"}
    nova = mark_fit.turns("nova", [-321.0, 387.4, 222.2, -175.4, -2.4, 43.9], [-216.33, -34.51, -80.92, 29.65, 86.91, 9.63])
    assert nova["tool"] == mark_fit.euler(-175.4, -2.4, 43.9)
    assert np.array(nova["wrist"]) == pytest.approx(np.array(nova["tool"]) @ np.array(mark_fit.rz(-9.63)))


def test_a_tool_that_tilts_and_turns_tells_the_whole_offset_without_a_touched_cross():
    turns_of = [mark_fit.euler(180.0 + 6 * (k % 3 - 1), 5.0 * (k % 2) - 3.0, 40.0 * k) for k in range(len(TIPS))]
    camera, tips = readings(turns_of)
    found = mark_fit.fit(camera, tips, turns_of)
    assert found["offset_mm"] == pytest.approx(OFFSET, abs=1e-4) and found["mean_error_mm"] < 1e-4
    assert np.array(found["R"]) == pytest.approx(np.array(ROTATION), abs=1e-6) and found["t"] == pytest.approx(SHIFT, abs=1e-4)
    assert found["offset_sd_mm"] is not None and found["offset_sd_mm"] < mark_fit.OFFSET_SD_LIMIT_MM
    assert found["robot_points_mm"][0] == pytest.approx([TIPS[0][k] + apply(turns_of[0], OFFSET)[k] for k in range(3)], abs=1e-4)


def test_a_robot_that_turns_about_the_vertical_only_needs_one_touched_cross_for_the_marks_height():
    turns_of = [mark_fit.rz(45.0 * k) for k in range(len(TIPS))]
    camera, tips = readings(turns_of)
    with pytest.raises(FitError, match="no cross was touched with the tip for the height"):
        mark_fit.fit(camera, tips, turns_of)
    turns_of[3] = None  # this one is a tape cross the tip touched
    camera, tips = readings(turns_of)
    found = mark_fit.fit(camera, tips, turns_of)
    assert found["offset_mm"] == pytest.approx(OFFSET, abs=1e-4) and found["max_error_mm"] < 1e-4
    assert found["robot_points_mm"][3] == pytest.approx(TIPS[3])  # the cross is where the tip was


def test_one_direction_in_every_reading_is_refused_and_an_offset_known_from_before_is_used_instead():
    same = [mark_fit.rz(-70.4)] * len(TIPS)
    camera, tips = readings(same)
    with pytest.raises(FitError, match="the tool had the same direction in all"):
        mark_fit.fit(camera, tips, same)
    found = mark_fit.fit(camera, tips, same, known_offset_mm=OFFSET)
    assert found["mean_error_mm"] < 1e-6 and found["offset_sd_mm"] is None and found["t"] == pytest.approx(SHIFT, abs=1e-6)
    by_name = [{"tool": turn} for turn in same]
    with pytest.raises(FitError, match="same direction"):
        mark_fit.best(camera, tips, by_name)
    kept = mark_fit.best(camera, tips, by_name, {"mark_on": "tool", "offset_mm": OFFSET})
    assert kept["offset_from"] == "the calibration in use" and kept["mark_on"] == "tool" and kept["mean_error_mm"] < 1e-6
    assert mark_fit.best(camera[:4], tips[:4], by_name[:4], {"mark_on": "tool", "offset_mm": OFFSET})["mean_error_mm"] < 1e-6  # 4 are enough then


def test_too_few_readings_and_a_weakly_turned_tool_are_refused_with_what_to_do():
    turns_of = [mark_fit.rz(45.0 * k) for k in range(5)] + [None]
    camera, tips = readings(turns_of, tips=TIPS[:6])
    with pytest.raises(FitError, match="6 readings or more are needed to find where the mark sits"):
        mark_fit.fit(camera[:5], tips[:5], turns_of[:5])
    assert mark_fit.fit(camera, tips, turns_of)["offset_mm"] == pytest.approx(OFFSET, abs=1e-4)
    barely = [mark_fit.euler(180.0 + 0.1 * k, 0.1 * k, 0.2 * k) for k in range(len(TIPS))]  # a tilting tool, hardly moved
    camera, tips = readings(barely)
    with pytest.raises(FitError, match="take more readings with the tool turned further"):
        mark_fit.fit(camera, tips, barely)
    pinned = [mark_fit.rz(0.2 * k) for k in range(7)] + [None]  # one touched cross pins the shift: the offset shows without a turn
    camera, tips = readings(pinned)
    assert mark_fit.fit(camera, tips, pinned)["offset_mm"] == pytest.approx(OFFSET, abs=1e-4)
    with pytest.raises(FitError, match="needs 4 readings or more"):
        mark_fit.best(camera[:3], tips[:3], [{"tool": turn} for turn in barely[:3]])


def test_the_part_that_carries_the_mark_is_the_one_that_fits_and_crosses_alone_are_the_plain_fit():
    right = [mark_fit.rz(45.0 * k) for k in range(len(TIPS) - 1)] + [None]
    camera, tips = readings(right)
    by_name = [None if turn is None else {"tool": turn, "forearm": mark_fit.rz(17.0 * k * k)} for k, turn in enumerate(right)]
    found = mark_fit.best(camera, tips, by_name)
    assert found["mark_on"] == "tool" and found["offset_from"] == "these readings" and found["offset_mm"] == pytest.approx(OFFSET, abs=1e-4)
    plain = mark_fit.best(camera, [camera and apply(ROTATION, point) for point in camera], [None] * len(camera))
    assert plain["mark_on"] is None and plain["offset_mm"] is None and plain["offset_from"] is None and len(plain["errors_mm"]) == len(camera)


def test_readings_a_millimetre_off_still_give_the_offset_within_two_millimetres():
    turns_of = [mark_fit.rz(45.0 * k) for k in range(len(TIPS) - 2)] + [None, None]
    camera, tips = readings(turns_of)
    shaken = [[value + (1.0 if (k + axis) % 2 else -1.0) * 0.6 for axis, value in enumerate(point)] for k, point in enumerate(camera)]
    found = mark_fit.fit(shaken, tips, turns_of)
    assert math.dist(found["offset_mm"], OFFSET) < 2.0 and 0.2 < found["mean_error_mm"] < 2.0 and found["offset_sd_mm"] > 0.0
