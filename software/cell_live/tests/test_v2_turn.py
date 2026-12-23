"""The Nova 2 turns each candy so it lies right in the box (control/v2_turn.py, asked for at the cell on 8 Dec 2026)."""

import time

import pytest

from cell_live.control.run_context import BoxState
from cell_live.control.v2_devices import NovaInputs
from cell_live.control.v2_nova import NovaArm
from cell_live.control.v2_pick_steps import m1_close_lid, m1_place_card, nova_place_candy
from cell_live.control.v2_turn import gap_along, wrap90
from cell_live.tests import test_v2_arms as base
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.v2_fakes import DASHBOARD, robots, thing

FRAMED = [{**thing("candy", 800, 250), "box": (740, 220, 860, 280)}, {**thing("candy", 830, 280), "box": (770, 250, 890, 310)},
          base.SEEN[2], {**thing("box", 276, 567), "box": (212, 482, 340, 652)}, base.SEEN[4]]  # the box stands 128 px wide and 170 px long


def locate(robot, frame, objects):
    """The five things of the picture at their fixed places; two points of a line by a plain map: x along u, y against v."""
    return base.POINTS[robot] if len(objects) == 5 else [[one["u"], -one["v"], 100.0] for one in objects]


def test_a_line_keeps_its_direction_within_a_half_turn():
    assert [wrap90(angle) for angle in (150.0, 210.0, -90.0, 90.0, 30.0)] == [-30.0, 30.0, 90.0, 90.0, 30.0]


@pytest.mark.parametrize("manner, turn", [("across", 30), ("along", -60), ("as_it_lies", 0)])
def test_each_candy_is_turned_on_the_way_to_the_box_and_the_tool_turns_back(manner, turn):
    """A candy whose long side lies 30 deg off the picture's x axis is -30 deg in the robot's X/Y here; the box's long side is at 90."""
    ctx = base.context(base.POINTS, locate=locate, direction=lambda frame, found: 30.0, candy_manner=manner, turn_sign=1)
    ctx.vision.detect = lambda frame: FRAMED
    box = BoxState(1)
    nova_place_candy(ctx, box)
    assert ctx.nova.turns == [0, 0, 0, turn, turn, turn] * 2 + [0]  # to the candy, down, up as held; over the box, down, up turned; one park at the end
    assert len(box.placed) == 2 and (manner == "as_it_lies") == ("nova2 long side" not in box.box_at)


def test_without_a_measured_direction_the_candy_is_placed_as_it_lies_and_the_sign_can_switch_the_turn_off():
    for more in ({"direction": lambda frame, found: None}, {"direction": lambda frame, found: 30.0, "turn_sign": 0}):
        ctx = base.context(base.POINTS, **{"locate": locate, "candy_manner": "across", **more})
        ctx.vision.detect = lambda frame: FRAMED
        nova_place_candy(ctx, BoxState(1))
        assert set(ctx.nova.turns) == {0}


def test_the_step_between_the_two_candies_turns_with_the_box():
    x, y = gap_along((0.0, 40.0), 80.0)  # the box stands 10 deg off square
    assert round(x, 1) == 6.9 and round(y, 1) == 39.4 and gap_along((0.0, 40.0), None) == (0.0, 40.0) and gap_along((0.0, 40.0), 90.0)[1] == 40.0


def test_the_nova_2_turns_its_tool_only_about_the_vertical_and_never_more_than_a_quarter_turn():
    _m1, _m1_net, nova, net = robots()
    inputs = NovaInputs(nova)
    inputs.start()
    inputs.wait_first()
    arm = NovaArm(nova, inputs, 15, (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0), (1, 2), {"do": {3, 4}, "ao": 1, "ao_max_v": 5.0, "stop": {3: 0}},
                  0.5, FakeLog().command, sleep=lambda s: time.sleep(min(s, 0.005)))
    try:
        arm.open()
        arm.hold_from([-400.0, 0.0, 300.0, 180.0, 0.0, 40.0])
        arm.move_to(-300.0, 100.0, 200.0, turn_deg=30.0)
        assert net.commands(DASHBOARD)[-1] == "MovL(pose={-300.000,100.000,200.000,180.000,0.000,70.000})"
        arm.move_to(-300.0, 100.0, 250.0, turn_deg=-170.0)
        assert net.commands(DASHBOARD)[-1] == "MovL(pose={-300.000,100.000,250.000,180.000,0.000,-50.000})"
        arm.move_to(-300.0, 100.0, 300.0)
        assert net.commands(DASHBOARD)[-1] == "MovL(pose={-300.000,100.000,300.000,180.000,0.000,40.000})"
    finally:
        arm.close()
        inputs.stop()


@pytest.mark.parametrize("off_px, picked", [(10, (840, -280, 100)), (60, (-300, 150, 100))])
def test_a_candy_is_taken_at_the_middle_of_its_own_outline_unless_that_lies_far_from_its_frame(off_px, picked):
    """Asked for at the cell on 8 Dec 2026. The first in line is the candy at picture (830, 280); the stand-in map gives (u, -v)."""
    def outline(frame, found):
        found.setdefault("outline", (0.0, (found["u"] + off_px, found["v"])))
        return 0.0

    ctx = base.context(base.POINTS, locate=locate, direction=outline, candy_manner="as_it_lies")
    ctx.vision.detect = lambda frame: [dict(row) for row in (FRAMED if "grip" not in ctx.nova.calls else [FRAMED[0], *base.SEEN[1:]])]  # a new picture, new rows
    nova_place_candy(ctx, BoxState(1))
    downs = [call for call in ctx.nova.calls if isinstance(call, tuple) and call[2] == 100]
    assert downs[0] == picked


def test_the_tool_correction_turns_with_the_tool_at_the_place():
    """8 Dec 2026: the cup comes down about 10 mm beside the point the robot is sent to; turned a quarter turn, so is that offset."""
    ctx = base.context(base.POINTS, locate=locate, direction=lambda frame, found: 0.0, candy_manner="along", turn_sign=1, nova_tool_mm=(0.0, -10.0))
    ctx.vision.detect = lambda frame: [dict(row) for row in FRAMED]
    nova_place_candy(ctx, BoxState(1))
    assert ctx.nova.turns[:6] == [0, 0, 0, 90, 90, 90]
    assert (-300, 140, 100) in ctx.nova.calls  # the pick: the candy's place less 10 mm in y
    assert (-465, 200, 150) in ctx.nova.calls  # the place: 25 mm before the box's middle, and the correction turned to +10 mm in x


BOX_CORNERS = [(212.0, 482.0), (340.0, 482.0), (340.0, 652.0), (212.0, 652.0)]  # the outline lies where the camera's frame lies


@pytest.mark.parametrize("corners, picture_deg, turn, step_x", [
    (BOX_CORNERS, 80.0, -50, 49.2),  # believed: the box's long side at -80 deg for the robot, the candy at -30: as V1, box minus candy
    ([(u + 200.0, v) for u, v in BOX_CORNERS], 80.0, -60, 50.0),  # the outline lies elsewhere: the frame's long side (90 deg) is used
    (BOX_CORNERS, 30.0, -60, 50.0),  # 60 deg off the frame's long side: the box cannot lie like that on the conveyor
])
def test_the_box_direction_is_measured_on_the_open_box_as_on_the_v1_cell(corners, picture_deg, turn, step_x):
    """10 Dec 2026: "It used to rotate candy depends on the box position and place straight in the box" (control/turn.py)."""
    def outline(frame, found):
        if found.get("type") == "box":
            found.setdefault("outline", (picture_deg, (276.0, 567.0), corners))
            return picture_deg
        return 30.0

    ctx = base.context(base.POINTS, locate=locate, direction=outline, candy_manner="along", turn_sign=1)
    ctx.vision.detect = lambda frame: [dict(row) for row in FRAMED]
    nova_place_candy(ctx, BoxState(1))
    assert ctx.nova.turns == [0, 0, 0, turn, turn, turn] * 2 + [0]
    lowered = [call for call in ctx.nova.calls if isinstance(call, tuple) and call[2] == 150]
    assert abs((lowered[1][0] - lowered[0][0]) - step_x) <= 1  # the step between the two candies turns with the box


def test_a_turn_made_for_one_candy_is_never_carried_into_the_next():
    """10 Dec 2026, runs 20261210_140756 and 140916: the turns added up until the wrist was wound to 246 deg (alarm 3)."""
    _m1, _m1_net, nova, net = robots()
    inputs = NovaInputs(nova)
    inputs.start()
    inputs.wait_first()
    arm = NovaArm(nova, inputs, 15, (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0), (1, 2), {"do": {3, 4}, "ao": 1, "ao_max_v": 5.0, "stop": {3: 0}},
                  0.5, FakeLog().command, sleep=lambda s: time.sleep(min(s, 0.005)), tool_direction=[180.0, 0.0, 40.0])
    try:
        arm.open()
        for _candy in range(3):
            arm.hold_from([-300.0, 100.0, 200.0, 180.0, 0.0, -50.0])  # where the last turn left the tool
            arm.move_to(-300.0, 100.0, 200.0)
            assert net.commands(DASHBOARD)[-1].endswith(",180.000,0.000,40.000})")  # back in the taught direction
            arm.move_to(-300.0, 100.0, 250.0, turn_deg=-90.0)
            assert net.commands(DASHBOARD)[-1].endswith(",180.000,0.000,-50.000})")  # the quarter turn, counted from it every time
    finally:
        arm.close()
        inputs.stop()


def test_a_wound_wrist_refuses_a_run_and_an_alarm_does_not():
    from cell_live.control.v2_gate import V2Facts
    from cell_live.control.v2_nova_gate import check_park, check_ready
    from cell_live.tests.v2_fakes import ready_config

    config = ready_config()

    def said(check, joints, mode):
        fields = {"robot_mode": mode, "pose_mm_deg": [-414.6, -153.7, 222.2, -175.5, -2.4, -121.8], "joints_deg": joints}
        problems, notes = [], []
        check(V2Facts(config, {}, {}, {}, {}, {"fields": fields, "calibration": base.OK_CAL}), problems, notes)
        return problems, notes

    wound, straight = [-145.3, -31.0, -102.5, 44.1, 95.1, 246.4], [-145.3, -31.0, -102.5, 44.1, 95.1, 81.0]  # the first: after run 20261210_140916
    problems, notes = said(check_ready, wound, 9)
    assert len(problems) == 1 and "wrist is turned +166 deg" in problems[0] and "nova_park" in problems[0] and any("alarm" in note for note in notes)
    assert said(check_ready, straight, 5)[0] == []
    problems, notes = said(check_park, wound, 9)  # the park move is the way out: it may start with an alarm and a wound wrist
    assert problems == [] and any("alarm" in note for note in notes)


def test_the_m1_pro_goes_from_the_card_to_the_lid_without_its_park_place_and_turns_the_lid_to_the_box():
    """Asked for on 10 Dec 2026. For the stand-in map a picture angle of 80 deg is -80 deg for the robot: box -80, lid -60, turn -20."""
    rows = [*base.SEEN[:3], {**thing("box", 276, 567), "box": (212, 482, 340, 652)}, {**thing("lid", 416, 570), "box": (352, 485, 480, 655)}]

    def outline(frame, found):
        x1, y1, x2, y2 = found["box"]
        angle = {"box": 80.0, "lid": 60.0}.get(found["type"], 0.0)
        found.setdefault("outline", (angle, ((x1 + x2) / 2, (y1 + y2) / 2), [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]))
        return angle

    ctx, box = base.context(base.POINTS, locate=locate, direction=outline, m1_turn_sign=1), BoxState(1)
    ctx.vision.detect = lambda frame: [dict(row) for row in rows]
    m1_place_card(ctx, box)
    assert ctx.m1.calls[-1] == (215, 203, 200) and round(box.box_at["m1pro lid"][1]) == -20  # it stays above the box; the lid and its turn are known
    ctx.m1.calls.clear()
    ctx.vision.detect = lambda frame: []  # the lid step needs no picture of its own
    m1_close_lid(ctx, box)
    assert ctx.m1.calls[1:4] == [(215, 203, 200), (150, 250, 200), (150, 250, 115)] and ctx.m1.calls[-1] == (215, 100, 200)
    assert ctx.m1.turns[-4:] == [-20, -20, -20, 0] and ctx.m1.calls.count((215, 100, 200)) == 1 and box.lid == "closed by the M1 Pro"


def test_a_box_cut_by_the_pictures_border_is_taken_as_lying_across_the_conveyor():
    """Run 20261214_165738, the M1 Pro's stop: the outline of the cut box read 82 deg on a box that stood straight, and
    its lid would have been turned 6 deg."""
    from types import SimpleNamespace

    from cell_live.control import v2_turn
    from cell_live.tests.control_fakes import FakeLog

    log = FakeLog()
    ctx = SimpleNamespace(direction=lambda frame, found: 82.0, log=log)
    assert v2_turn.box_picture_deg(ctx, None, {"cut": "left", "box": (0, 0, 10, 10)}) == 90.0
    assert any("cut by the picture's left border" in str(row) for row in log.rows)
    assert v2_turn.box_picture_deg(ctx, None, {"cut": "left", "box": (0, 0, 10, 10), "opening": {"long_deg": 82.0}}) == 90.0  # not a box known to have one
    opened = {"cut": "left", "box": (0, 0, 10, 10), "opening": {"long_deg": 82.0, "used": True}}
    assert v2_turn.box_picture_deg(ctx, None, opened) == 82.0  # its opening is whole in the picture: that box did stand 8 deg off (165808)
    assert "long side of its opening at +82 deg" in str(log.rows[-1])
    assert v2_turn.box_picture_deg(ctx, None, {**opened, "opening": {"long_deg": 10.0, "used": True}}) == 90.0  # not a direction a box on this conveyor has


def test_the_m1_pro_turns_the_card_to_the_box_as_it_turns_the_lid_and_sets_both_at_the_boxs_opening():
    """Asked for on 14 Dec 2026: card and lid in the middle of the box. Box at -80 deg for the robot, card at -70: the card turns -10."""
    box_row = {**thing("box", 276, 567), "box": (212, 482, 340, 652), "opening": {"centre": (276.0, 567.0), "long_deg": 80.0, "ray": ([221.0, 199.0, 1000.0], [0.0, 0.0, -1.0])}}
    rows = [*base.SEEN[:2], {**thing("card", 358, 293), "box": (300, 210, 420, 380)}, box_row, {**thing("lid", 416, 570), "box": (352, 485, 480, 655)}]

    def outline(frame, found):
        x1, y1, x2, y2 = found["box"]
        angle = {"box": 80.0, "lid": 60.0, "card": 70.0}.get(found["type"], 0.0)
        found.setdefault("outline", (angle, ((x1 + x2) / 2, (y1 + y2) / 2), [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]))
        return angle

    ctx, box = base.context(base.POINTS, locate=locate, direction=outline, m1_turn_sign=1, lid_heights={"green": (115.0, 125.0)},
                            box_colour=lambda frame, found: "green"), BoxState(1)
    ctx.vision.detect = lambda frame: [dict(row) for row in rows]
    m1_place_card(ctx, box)
    assert box.box_at["m1pro"][:2] == [221.0, 199.0]  # the opening's middle at the rim, not (215, 203) by the frame's sides
    assert any("at its rim's height z = 124 mm is (221, 199) mm" in str(row) for row in ctx.log.rows)
    moves = [call for call in ctx.m1.calls if isinstance(call, tuple)]
    assert moves[-3:] == [(221, 199, 200), (221, 199, 130), (221, 199, 200)] and ctx.m1.turns[-3:] == [-10, -10, -10]
    assert ctx.m1.turns[:-3] == [0] * (len(ctx.m1.turns) - 3)  # to the card and down on it the tool is not turned
    assert any("card long side at -70 deg, box long side at -80 deg" in str(row) for row in ctx.log.rows)
    ctx.m1.calls.clear()
    m1_close_lid(ctx, box)
    assert (221, 199, 125) in ctx.m1.calls and ctx.m1.turns[-4:] == [-20, -20, -20, 0]  # the lid at the same place, turned by its own angle
