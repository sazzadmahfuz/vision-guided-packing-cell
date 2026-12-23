"""Places, sizes and directions on the level of a taught height (control/v2_level.py, v2_flat.py; 14 Dec 2026)."""

import math
from types import SimpleNamespace

import pytest

from cell_live.control import v2_find, v2_flat, v2_level, v2_turn
from cell_live.control.run_context import BoxState
from cell_live.control.v2_pick_steps import m1_place_card
from cell_live.tests import test_v2_arms as base
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.v2_fakes import thing

EYE = [-15.0, 472.0, 823.0]  # where the camera hung for the M1 Pro on 14 Dec 2026 (software/cell_live/calibration/calib3d_m1.json)
SPEC = SimpleNamespace(robot="m1pro", name="M1 Pro", heights={"card_pick": 81.7, "lid_pick": 101.7})


def turned(middle, size, deg):
    """The four corners of a rectangle on a level plane."""
    (cx, cy), (long_mm, short_mm), turn = middle, size, math.radians(deg)
    return [(cx + a * long_mm / 2 * math.cos(turn) - b * short_mm / 2 * math.sin(turn), cy + a * long_mm / 2 * math.sin(turn) + b * short_mm / 2 * math.cos(turn))
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def at_height(z_mm):
    """A camera whose picture points are the robot's mm on the level z_mm: what a line of sight gives there."""
    return lambda robot, frame, objects: [[one["u"], one["v"], z_mm] for one in objects]


def cell(z_mm, **more):
    return SimpleNamespace(log=FakeLog(), eye=lambda robot: EYE, locate=at_height(z_mm), direction=None, **more)


def test_a_point_is_taken_where_its_line_of_sight_meets_the_level_of_the_taught_height():
    """Step picture 20261214_182926: the depth picture read the flat card at z = 96.6 mm where it lies at 81.7, and the
    card's place by that reading lay 4 mm from where its line of sight meets the taught height."""
    seen = [8.2, 254.5, 96.6]
    level = v2_level.on_level(EYE, seen, 81.7)
    assert level[2] == 81.7 and level[0] == pytest.approx(8.7, abs=0.1) and level[1] == pytest.approx(250.0, abs=0.1)
    assert v2_level.on_level(EYE, level, 96.6)[:2] == pytest.approx(seen[:2], abs=0.01)  # one line of sight
    assert v2_level.on_level(None, seen, 81.7) is None and v2_level.on_level(EYE, [1.0, 2.0, 823.0], 81.7) is None
    ctx = SimpleNamespace(eye=lambda robot: EYE, locate=lambda robot, frame, objects: [[8.2, 254.5, 96.6] for _one in objects])
    assert v2_level.level_points(ctx, "m1pro", None, {"type": "card"}, [(300.0, 290.0)], 81.7)[0] == pytest.approx(level)
    ctx.locate = lambda robot, frame, objects: [None]
    assert v2_level.level_points(ctx, "m1pro", None, {}, [(1.0, 2.0)], 81.7) is None  # a point without a place
    assert v2_level.level_points(SimpleNamespace(locate=ctx.locate), "m1pro", None, {}, [(1.0, 2.0)], 81.7) is None  # a run built without the camera's place
    assert v2_level.camera_eye(SimpleNamespace(), "m1pro") is None


@pytest.mark.parametrize("deg", [0.0, 4.4, -12.0, 35.0, 90.0])
def test_the_rectangle_round_the_points_of_a_face_gives_its_middle_its_sides_and_its_direction(deg):
    corners = turned((239.0, 155.0), (144.0, 105.0), deg)
    inner = turned((239.0, 155.0), (60.0, 30.0), deg + 20.0)  # points inside change nothing
    middle, long_deg, size = v2_level.rectangle(corners + inner)
    assert middle == pytest.approx((239.0, 155.0), abs=0.01) and size == pytest.approx((144.0, 105.0), abs=0.01)
    assert abs(v2_turn.wrap90(long_deg - deg)) < 0.01 and -90.0 < long_deg <= 90.0
    assert v2_level.rectangle(corners[:2]) is None and v2_level.rectangle([(0, 0), (1, 1), (2, 2)]) is None  # no area


def test_a_direction_is_measured_on_one_level_and_loses_the_lean_of_the_picture():
    """The camera looks 6.5 deg off the vertical: two ends of a line taken at one camera depth lie at two heights for
    the robot, and a box that stood square read 4 deg at the M1 Pro's stop."""
    ends = [[100.0, 0.0, 100.0], [100.0, 60.0, 130.0]]
    ctx = SimpleNamespace(locate=lambda robot, frame, objects: ends)
    found = {"u": 70.0, "v": 580.0, "box": (0, 490, 140, 680)}
    assert v2_turn._in_robot(ctx, "m1pro", None, found, 0.0) == 90.0  # as before 14 Dec 2026, and still for a run without the camera's place
    ctx.eye = lambda robot: [0.0, 0.0, 800.0]
    assert v2_turn._in_robot(ctx, "m1pro", None, found, 0.0) == pytest.approx(85.9, abs=0.1)
    assert v2_turn._in_robot(ctx, "m1pro", None, found, 0.0, read=False) == 90.0  # a direction that is only assumed is no line in the picture
    log = FakeLog()
    cut = {"cut": "left", "box": (0, 490, 140, 680), "u": 70.0, "v": 580.0}
    assert v2_turn.box_picture_deg(SimpleNamespace(direction=None, log=log), None, cut) == 90.0 and cut["long_assumed"] is True
    step = v2_level.away_from(EYE, (233.0, 46.0), 4.4)
    assert step[0] > 0.99 and v2_level.away_from(EYE, (233.0, 46.0), 94.4)[1] < -0.99  # away from the camera: toward +x and toward -y there


def test_the_tool_turns_by_the_direction_measured_on_the_things_own_face_and_a_square_lid_takes_the_smaller_turn():
    """Runs 20261214_182854 and 182711. The green lid lay at +2.8 deg, its box at +4.4; the tool turned +3.6 deg and the
    lid then lay at +0.1 to +0.5 deg: a turn of the M1 Pro's tool to plus turns what it holds to minus in its X/Y, so
    v2.m1_turn_sign is -1. The blue lid measures 145 by 143 mm: either side may be read as its long one."""
    ctx = SimpleNamespace(m1_turn_sign=-1, direction=lambda frame, found: None, log=FakeLog())
    assert v2_turn.lid_turn(ctx, SPEC, None, {"type": "lid"}, 4.4, own_deg=2.8) == pytest.approx(-1.6)
    assert v2_turn.lid_turn(ctx, SPEC, None, {"type": "lid"}, 5.0, own_deg=-88.0) == 0.0 and "not believed" in str(ctx.log.rows[-1])
    assert v2_turn.lid_turn(ctx, SPEC, None, {"type": "lid"}, 5.0, own_deg=-88.0, square=True) == pytest.approx(-3.0)
    assert v2_turn.lid_turn(ctx, SPEC, None, {"type": "lid"}, None, own_deg=2.8) == 0.0  # no box direction: set down as it lies


def test_a_card_and_a_lid_are_taken_at_the_middle_of_their_own_face_at_the_taught_height():
    """Step picture 20261214_182926: the card's frame gave (8, 254) mm, its own middle lies at (4, 248)."""
    ctx = cell(81.7)
    face = {"hull": turned((4.3, 247.9), (137.0, 95.0), 2.2), "centre": (4.3, 247.9)}
    card = {"type": "card", "box": (267, 202, 410, 393), "face": face}
    place, deg, size = v2_flat.flat_place(ctx, SPEC, None, card, [8.2, 254.5, 96.6], 81.7, "card")
    assert place == [4.3, 247.9, 96.6] and deg == pytest.approx(2.2, abs=0.01) and size == pytest.approx((137.0, 95.0), abs=0.01)
    assert "the middle of its face in the colour picture" in str(ctx.log.rows[-1]) and "(its frame gave (8, 254))" in str(ctx.log.rows[-1])
    corners = turned((228.0, 232.0), (148.0, 144.0), -1.5)

    def outline(frame, found):
        found.setdefault("outline", (88.5, (318.0, 569.0), corners))

    ctx.direction, ctx.locate = outline, at_height(100.2)  # no face (the blue lid on the grey belt): the outline Choton's code measures, when it fits the frame
    xs, ys = [point[0] for point in corners], [point[1] for point in corners]
    lid = {"type": "lid", "box": (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3), "face": None}
    place, deg, size = v2_flat.flat_place(ctx, SPEC, None, lid, [224.4, 236.6, 108.2], 100.2, "lid")
    assert place[:2] == [228.0, 232.0] and size == pytest.approx((148.0, 144.0), abs=0.01) and "its outline" in str(ctx.log.rows[-1])
    loose = {"type": "lid", "box": (min(xs) - 150, min(ys) - 3, max(xs) + 3, max(ys) + 3), "face": None}  # the outline does not fit the frame
    assert v2_flat.flat_place(ctx, SPEC, None, loose, [224.4, 236.6, 108.2], 100.2, "lid") == ([224.4, 236.6, 108.2], None, None)
    assert "its place is the one by the camera's frame" in str(ctx.log.rows[-1])
    ctx.locate = at_height(81.7)
    far = {"type": "card", "box": (267, 202, 410, 393), "face": {"hull": turned((40.0, 247.9), (137.0, 95.0), 0.0)}}  # another thing
    assert v2_flat.flat_place(ctx, SPEC, None, far, [8.2, 254.5, 96.6], 81.7, "card")[0] == [8.2, 254.5, 96.6] and "not used" in str(ctx.log.rows[-1])
    assert v2_flat.flat_place(ctx, SPEC, None, card, [8.2, 254.5, 96.6], None, "card")[1] is None  # no height taught: nothing is measured
    assert v2_flat.lid_level(SimpleNamespace(lid_heights={"blue": (100.2, 135.3), "red": (None, None)}), SPEC, "blue") == 100.2
    assert v2_flat.lid_level(SimpleNamespace(lid_heights={"red": (None, None)}), SPEC, "red") == 101.7  # the general lid height


def test_the_green_boxs_middle_is_its_opening_in_mm_with_its_two_far_sides_set_right_by_its_lids_size():
    """Step picture 20261214_182926: the white of the opening measures 126 by 85 mm on the level of the rim, the lid's
    face 142 by 104; the far walls' inner faces are green at the top and hide 6 and 9 mm of the opening. The run read
    the box's middle 5 mm toward the lid."""
    ctx = cell(118.0, lid_heights={"green": (100.8, 119.5)})
    spec = SimpleNamespace(robot="m1pro", name="M1 Pro")
    opening = {"centre": (233.0, 46.0), "long_deg": 85.0, "ray": ([233.0, 46.0, 500.0], [0.0, 0.0, -1.0]), "hull": turned((233.0, 46.0), (126.0, 85.0), 0.0)}
    objects, points, centre = [{"type": "box", "box": (0, 491, 143, 687), "opening": opening}], [[243.0, 32.0, 98.0]], [243.0, 32.0, 98.0]
    box = BoxState(1)
    place = v2_find.by_opening(ctx, spec, objects, points, box, centre, "green", "picture", (142.0, 104.0))
    assert place[:2] == pytest.approx([236.2, 41.2], abs=0.11) and place[2] == 98.0 and box.box_at["m1pro"] == place
    assert "its far walls hide 6 and 10 mm of it: its middle is (236, 41) mm" in str(ctx.log.rows[-1])
    assert opening["robot_deg"] == pytest.approx(0.0, abs=0.01) and opening["used"] is True  # the box's direction, measured in mm
    plain = v2_find.by_opening(ctx, spec, [{**objects[0], "opening": dict(opening)}], points, BoxState(2), centre, "green", "picture")
    assert plain[:2] == [233.0, 46.0] and "it measures 126 by 85 mm" in str(ctx.log.rows[-1])  # no lid measured: the white part's own middle
    other = v2_find.by_opening(ctx, spec, [{**objects[0], "opening": dict(opening)}], points, BoxState(3), centre, "green", "picture", (175.0, 90.0))
    assert other[:2] == [233.0, 46.0]  # a lid that cannot be this box's (40 mm longer, narrower than the opening): nothing is moved
    old = v2_find.by_opening(ctx, spec, [{**objects[0], "opening": {key: value for key, value in opening.items() if key != "hull"}}], points, BoxState(4), centre, "green")
    assert old[:2] == [233.0, 46.0]  # without the picture: the middle's line of sight at the rim's height, as on the afternoon of 14 Dec


def test_the_m1_pro_picks_the_card_at_the_middle_of_its_face_and_sets_it_at_the_boxs_middle():
    """Through the step: the frame's middle gives (-10, 266) mm, the face's middle lies 5 mm from it."""
    def locate(robot, frame, objects):
        return base.POINTS[robot] if len(objects) == 5 else [[one["u"] - 368.0, one["v"] - 27.0, 98.0] for one in objects]

    face = {"hull": [(342.0, 276.0), (382.0, 276.0), (382.0, 304.0), (342.0, 304.0)], "centre": (362.0, 290.0)}
    rows = [*base.SEEN[:2], {**thing("card", 358, 293), "box": (300, 210, 420, 380), "face": face}, *base.SEEN[3:]]
    ctx, box = base.context(base.POINTS, locate=locate, eye=lambda robot: [0.0, 0.0, 800.0]), BoxState(1)
    ctx.vision.detect = lambda frame: [dict(row) for row in rows]
    m1_place_card(ctx, box)
    moves = [call for call in ctx.m1.calls if isinstance(call, tuple)]
    assert moves[1:3] == [(-6, 263, 200), (-6, 263, 98)] and moves[-3:] == [(215, 203, 200), (215, 203, 130), (215, 203, 200)]
    assert any("card: the middle of its face in the colour picture" in str(row) for row in ctx.log.rows)
